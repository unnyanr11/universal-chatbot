"""Durable, bounded JSON workflows over an explicit set of local operations."""

import json
import re
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, cast, false, func, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError

from . import booking
from .context import database, identity, project_scope, require_writer
from .conversation_workflows import PUBLIC_NODES, Trigger, json_path
from .database import Assistant, AuditEvent, Operation, Workflow, WorkflowRun, WorkflowVersion
from .intent_matching import match_trigger
from .knowledge import retrieve

router = APIRouter(prefix="/v1/projects/{project_id}")


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal[
        "collect",
        "validate",
        "branch",
        "knowledge",
        "rest_lookup",
        "services",
        "slots",
        "propose_booking",
        "confirmation",
        "message",
        "set_variable",
        "end",
    ]
    key: str = Field(default="input", pattern=r"^[a-z][a-zA-Z0-9_]{0,39}$")
    label: str = Field(default="", max_length=200)
    value_type: Literal["string", "integer", "boolean"] = "string"
    arguments: dict[str, str | int | bool] = Field(default_factory=dict, max_length=8)
    equals: str | int | bool = ""
    target: int | None = Field(default=None, ge=0)
    next_target: int | None = Field(default=None, ge=0)
    else_target: int | None = Field(default=None, ge=0)

    def next_index(self, index: int, matched: bool = False) -> int:
        if self.type == "branch":
            target = self.target if matched else self.else_target
        else:
            target = self.next_target
        return target if target is not None else index + 1


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    nodes: list[Node] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def validate_graph(self):
        if self.nodes[-1].type != "end":
            raise ValueError("The final node must end the workflow")
        fields = set()
        for index, node in enumerate(self.nodes):
            if node.type == "collect":
                if node.key in fields:
                    raise ValueError("Input fields must be unique")
                fields.add(node.key)
            if node.type == "branch" and (
                node.target is None or not index < node.target < len(self.nodes)
            ):
                raise ValueError("Branches must target a later node; cycles are not allowed")
            for target in (node.next_target, node.else_target):
                if target is not None and not index < target < len(self.nodes):
                    raise ValueError("Connections must target a later step; cycles are not allowed")
            if node.type == "end" and (
                node.next_target is not None or node.else_target is not None
            ):
                raise ValueError("End steps cannot have outgoing connections")
            if node.type == "branch" and node.next_target is not None:
                raise ValueError("Branches use match and otherwise connections")
            if node.type != "branch" and node.else_target is not None:
                raise ValueError("Only branches have an otherwise connection")
            if node.type in {"message", "set_variable"} and "value" not in node.arguments:
                raise ValueError("Message and set variable steps require a value")
            if len(str(node.equals)) > 4000:
                raise ValueError("Comparison exceeds input budget")
            if any(len(str(v)) > 4000 for v in node.arguments.values()):
                raise ValueError("Argument exceeds input budget")
        return self


def check_definition(body: Definition):
    """Validate new saves, without invalidating legacy stored versions."""
    if sum(node.type == "rest_lookup" for node in body.nodes) > 1:
        raise HTTPException(422, "Only one REST lookup is allowed per workflow")
    incoming: dict[int, list[set[str]]] = {0: [set()]}
    for index, node in enumerate(body.nodes):
        if index not in incoming:
            raise HTTPException(422, f"Step {index + 1} cannot be reached from Start")
        available = set.intersection(*incoming[index])
        needed = {
            "knowledge": {"assistant_id", "query"},
            "rest_lookup": {"connection_id"},
            "slots": {"service_id"},
            "propose_booking": {"slot_id"},
            "message": {"value"},
            "set_variable": {"value"},
        }.get(node.type, set())
        if node.type == "rest_lookup" and (
            set(node.arguments) != {"connection_id"}
            or not isinstance(node.arguments.get("connection_id"), str)
            or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", node.arguments["connection_id"])
        ):
            raise HTTPException(422, f"Step {index + 1} must select a fixed REST connection")
        if any(key not in node.arguments or node.arguments[key] == "" for key in needed):
            raise HTTPException(422, f"Step {index + 1} has missing settings")
        references = {
            value[1:]
            for value in node.arguments.values()
            if isinstance(value, str) and value.startswith("$")
        }
        if node.type in {"branch", "validate"}:
            references.add(node.key)
        if not references.issubset(available):
            raise HTTPException(
                422, f"Step {index + 1} uses a variable not set on every incoming path"
            )
        if node.type == "confirmation" and "_operation" not in available:
            raise HTTPException(
                422, f"Step {index + 1} needs a booking proposal on every incoming path"
            )
        if node.type == "end":
            continue
        if node.type not in {"validate", "branch"}:
            available.add(node.key)
        if node.type == "propose_booking":
            available.add("_operation")
        if node.type == "confirmation":
            available.discard("_operation")
        destinations = {node.next_index(index)}
        if node.type == "branch":
            destinations.add(node.next_index(index, True))
        for destination in destinations:
            incoming.setdefault(destination, []).append(set(available))


class StartRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=8, max_length=100)
    dry_run: bool = True


class ResumeRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    value: str | int | bool | None = None
    approve: bool = False
    recover: bool = False


def own_run(db, run_id, project_id, user_id):
    run = db.scalar(
        select(WorkflowRun).where(
            WorkflowRun.id == run_id,
            WorkflowRun.project_id == project_id,
            WorkflowRun.user_id == user_id,
        )
    )
    if not run:
        raise HTTPException(404, "WORKFLOW_RUN_NOT_FOUND")
    return run


def run_record(db, run):
    definition = Definition.model_validate_json(
        db.get(WorkflowVersion, run.workflow_version_id).definition
    )
    current = (
        definition.nodes[run.cursor]
        if run.state not in {"succeeded", "failed", "cancelled"}
        and run.cursor < len(definition.nodes)
        else None
    )
    result = {
        "id": run.id,
        "state": run.state,
        "cursor": run.cursor,
        "revision": run.revision,
        "dry_run": run.dry_run,
        "lease_until": run.lease_until,
        "variables": json.loads(run.variables),
        "trace": json.loads(run.trace),
        "next": current.model_dump() if current else None,
    }
    op_id = result["variables"].get("_operation")
    if op_id:
        op = db.get(Operation, op_id)
        if op and op.user_id == run.user_id and op.project_id == run.project_id:
            result["approval"] = booking.receipt(db, op)
    return result


def resolve_arguments(arguments, variables):
    result = {}
    for key, value in arguments.items():
        if isinstance(value, str) and value.startswith("$"):
            if value[1:] not in variables:
                raise ValueError("MISSING_VARIABLE_" + value[1:])
            result[key] = variables[value[1:]]
        else:
            result[key] = value
    return result


def drive(db, run, scope, session, revision, value=None, approve=False, initial=False):
    now = int(time.time())
    if run.state in {"succeeded", "failed", "cancelled"}:
        return run_record(db, run)
    if run.state == "running" and run.lease_until >= now:
        raise HTTPException(409, "WORKFLOW_BUSY")
    claimed = db.execute(
        update(WorkflowRun)
        .where(WorkflowRun.id == run.id, WorkflowRun.revision == revision)
        .values(state="running", revision=WorkflowRun.revision + 1, lease_until=now + 90)
        .returning(WorkflowRun.id)
    ).scalar_one_or_none()
    if not claimed:
        db.rollback()
        raise HTTPException(409, "WORKFLOW_CHANGED_REFRESH")
    db.commit()
    definition = Definition.model_validate_json(
        db.get(WorkflowVersion, run.workflow_version_id).definition
    )
    variables, trace = json.loads(run.variables), json.loads(run.trace)
    node = definition.nodes[run.cursor]
    try:
        if not initial and node.type == "collect":
            valid = {
                "string": type(value) is str and 0 < len(value) <= 4000,
                "integer": type(value) is int,
                "boolean": type(value) is bool,
            }[node.value_type]
            if not valid or approve:
                raise ValueError("INVALID_INPUT_TYPE")
            variables[node.key] = value
            trace.append({"node": run.cursor, "type": node.type, "state": "completed"})
            run.cursor = node.next_index(run.cursor)
            run.variables, run.trace = json.dumps(variables), json.dumps(trace)
            db.commit()
        elif not initial and node.type != "confirmation" and approve:
            raise ValueError("UNEXPECTED_APPROVAL")
        for _ in range(30):
            node = definition.nodes[run.cursor]
            output = None
            if node.type == "collect":
                run.state = "waiting"
                break
            arguments = resolve_arguments(node.arguments, variables)
            if node.type == "validate":
                if (
                    node.key not in variables
                    or type(variables[node.key]) is not type(node.equals)
                    or variables[node.key] != node.equals
                ):
                    raise ValueError("VALIDATION_FAILED_" + node.key)
            elif node.type == "branch":
                matched = (
                    node.key in variables
                    and type(variables[node.key]) is type(node.equals)
                    and variables[node.key] == node.equals
                )
                destination = node.next_index(run.cursor, matched)
                trace.append(
                    {
                        "node": run.cursor,
                        "type": node.type,
                        "state": "branched",
                        "matched": matched,
                        "destination": destination,
                    }
                )
                run.cursor = destination
                run.variables, run.trace = json.dumps(variables), json.dumps(trace)
                db.commit()
                continue
            elif node.type in {"message", "set_variable"}:
                output = arguments["value"]
                if type(output) not in (str, int, bool):
                    raise ValueError("EXPECTED_SCALAR_VALUE")
                if node.type == "message":
                    output = str(output)
                    if len(output) > 4000:
                        raise ValueError("MESSAGE_TOO_LONG")
            elif node.type == "services":
                output = booking.services(scope, db)["items"]
            elif node.type == "slots":
                output = booking.available_slots(str(arguments["service_id"]), scope, db)["items"]
            elif node.type == "knowledge":
                assistant = db.get(Assistant, arguments["assistant_id"])
                if not assistant or assistant.project_id != scope[0].id:
                    raise ValueError("ASSISTANT_NOT_FOUND")
                output = retrieve(db, assistant.id, str(arguments["query"]))
            elif node.type == "rest_lookup":
                from .rest_connections import connection_for, execute

                if run.dry_run:
                    raise ValueError("REST_LOOKUP_SKIPPED_DRY_RUN")
                connection = connection_for(scope, db, arguments["connection_id"])
                db.commit()
                output = execute(connection)
            elif node.type == "propose_booking":
                if run.dry_run:
                    output = {
                        "state": "simulated",
                        "arguments": arguments,
                        "notice": "Dry run; no appointment or action was created.",
                    }
                else:
                    op = booking.propose(
                        booking.Proposal(
                            kind="book",
                            slot_id=str(arguments["slot_id"]),
                            idempotency_key=f"workflow:{run.id}:{run.cursor}",
                        ),
                        scope,
                        session,
                        db,
                    )
                    variables["_operation"] = op["id"]
                    output = op
            elif node.type == "confirmation":
                if not approve:
                    run.state = "awaiting_confirmation"
                    break
                if run.dry_run:
                    output = {"state": "simulated", "notice": "Dry run; no booking executed."}
                else:
                    op_id = variables.get("_operation")
                    if not op_id:
                        raise ValueError("NO_PROPOSED_OPERATION")
                    output = booking.confirm(op_id, scope, session, db)
                    if output["state"] != "succeeded":
                        raise ValueError("BOOKING_" + output["state"].upper())
                approve = False
            elif node.type == "end":
                run.state = "succeeded"
                trace.append({"node": run.cursor, "type": node.type, "state": "completed"})
                run.cursor = len(definition.nodes)
                break
            if output is not None:
                variables[node.key] = output
            trace.append(
                {
                    "node": run.cursor,
                    "type": node.type,
                    "state": "simulated"
                    if run.dry_run and node.type in {"propose_booking", "confirmation"}
                    else "completed",
                    **({"message": output} if node.type == "message" else {}),
                }
            )
            run.cursor = node.next_index(run.cursor)
            run.variables, run.trace = json.dumps(variables), json.dumps(trace)
            db.commit()  # Each node is a recovery checkpoint; write tools use deterministic operation IDs.
        else:
            raise ValueError("WORKFLOW_STEP_BUDGET_EXHAUSTED")
    except (ValueError, KeyError, HTTPException) as exc:
        db.rollback()
        run = db.get(WorkflowRun, run.id)
        run.state = "failed"
        code = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        if not re.fullmatch(r"[A-Za-z0-9_]{1,100}", code):
            code = "WORKFLOW_STEP_FAILED"
        trace.append(
            {"node": run.cursor, "type": node.type, "state": "failed", "error": code[:200]}
        )
    run.variables, run.trace, run.lease_until = json.dumps(variables), json.dumps(trace), 0
    db.commit()
    return run_record(db, run)


@router.get("/workflows")
def workflows(scope=Depends(project_scope), db=Depends(database)):
    require_writer(scope)
    rows = list(
        db.scalars(
            select(Workflow)
            .where(Workflow.project_id == scope[0].id)
            .order_by(Workflow.id)
            .limit(100)
        )
    )
    items = {w.id: {"id": w.id, "name": w.name, "versions": []} for w in rows}
    if items:
        for version in db.scalars(
            select(WorkflowVersion)
            .where(WorkflowVersion.workflow_id.in_(items))
            .order_by(WorkflowVersion.workflow_id, WorkflowVersion.number)
        ):
            items[version.workflow_id]["versions"].append(
                {"number": version.number, "definition": json.loads(version.definition)}
            )
    return {"items": list(items.values())}


@router.get("/workflow-choices")
def workflow_choices(scope=Depends(project_scope), db=Depends(database)):
    """Small picker response: names and version ids, never graph content."""
    require_writer(scope)
    from .public_lookups import approved

    connection_ids = list(approved(db, scope[0].id))
    if db.bind.dialect.name == "postgresql":
        graph = cast(WorkflowVersion.definition, JSONB)["nodes"]
        nodes = func.jsonb_array_elements(graph).table_valued("value")
        node_type = cast(nodes.c.value, JSONB)["type"].astext
        first_type = graph[0]["type"].astext
        first_id = graph[0]["arguments"]["connection_id"].astext
    else:
        nodes = func.json_each(WorkflowVersion.definition, "$.nodes").table_valued("value")
        node_type = func.json_extract(nodes.c.value, "$.type")
        first_type = func.json_extract(WorkflowVersion.definition, "$.nodes[0].type")
        first_id = func.json_extract(
            WorkflowVersion.definition, "$.nodes[0].arguments.connection_id"
        )

    def has_unsupported(allowed):
        return (
            select(1)
            .select_from(nodes)
            .where(node_type.not_in(allowed))
            .correlate(WorkflowVersion)
            .exists()
        )

    external = (
        and_(
            first_type == "rest_lookup",
            first_id.in_(connection_ids),
            ~has_unsupported((PUBLIC_NODES - {"collect"}) | {"rest_lookup"}),
            select(func.count())
            .select_from(nodes)
            .where(node_type == "rest_lookup")
            .correlate(WorkflowVersion)
            .scalar_subquery()
            == 1,
        )
        if connection_ids
        else false()
    )
    rows = db.execute(
        select(
            WorkflowVersion.workflow_id.label("id"),
            WorkflowVersion.number,
            json_path(db, WorkflowVersion.definition, "name").label("name"),
            external.label("public_lookup"),
        )
        .join(Workflow)
        .where(Workflow.project_id == scope[0].id, or_(~has_unsupported(PUBLIC_NODES), external))
        .order_by(Workflow.created_at.desc(), Workflow.id, WorkflowVersion.number.desc())
        .limit(501)
    ).all()
    return {
        "items": [
            {
                "id": row.id,
                "number": row.number,
                "name": row.name,
                **({"public_lookup": True} if row.public_lookup else {}),
            }
            for row in rows[:500]
        ],
        "truncated": len(rows) > 500,
    }


class MatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=4000)
    triggers: list[Trigger] = Field(max_length=10)


@router.post("/workflow-trigger-test")
def test_match(body: MatchInput, scope=Depends(project_scope)):
    require_writer(scope)
    matched = match_trigger([trigger.model_dump() for trigger in body.triggers], body.text)
    return {"matched": matched}


@router.post("/workflows", status_code=201)
def create_workflow(
    body: Definition, scope=Depends(project_scope), session=Depends(identity), db=Depends(database)
):
    require_writer(scope)
    check_definition(body)
    workflow = Workflow(project_id=scope[0].id, name=body.name)
    db.add(workflow)
    db.flush()
    db.add(WorkflowVersion(workflow_id=workflow.id, number=1, definition=body.model_dump_json()))
    db.add(
        AuditEvent(
            project_id=scope[0].id,
            actor_id=session.user_id,
            kind="workflow_created",
            object_id=workflow.id,
        )
    )
    db.commit()
    return {"id": workflow.id, "version": 1}


@router.post("/workflows/{workflow_id}/versions", status_code=201)
def version_workflow(
    workflow_id: str, body: Definition, scope=Depends(project_scope), db=Depends(database)
):
    require_writer(scope)
    check_definition(body)
    workflow = db.scalar(
        select(Workflow).where(Workflow.id == workflow_id, Workflow.project_id == scope[0].id)
    )
    if not workflow:
        raise HTTPException(404, "WORKFLOW_NOT_FOUND")
    number = (
        db.scalar(
            select(func.max(WorkflowVersion.number)).where(
                WorkflowVersion.workflow_id == workflow.id
            )
        )
        or 0
    ) + 1
    db.add(
        WorkflowVersion(workflow_id=workflow.id, number=number, definition=body.model_dump_json())
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "WORKFLOW_VERSION_CONFLICT") from None
    return {"version": number}


@router.post("/workflows/{workflow_id}/runs", status_code=201)
def start_run(
    workflow_id: str,
    body: StartRun,
    scope=Depends(project_scope),
    session=Depends(identity),
    db=Depends(database),
):
    require_writer(scope)
    version = db.scalar(
        select(WorkflowVersion)
        .join(Workflow)
        .where(
            Workflow.id == workflow_id,
            Workflow.project_id == scope[0].id,
            WorkflowVersion.number == body.version,
        )
    )
    if not version:
        raise HTTPException(404, "WORKFLOW_VERSION_NOT_FOUND")
    previous = db.scalar(
        select(WorkflowRun).where(
            WorkflowRun.project_id == scope[0].id,
            WorkflowRun.user_id == session.user_id,
            WorkflowRun.idempotency_key == body.idempotency_key,
        )
    )
    if previous:
        if previous.workflow_version_id != version.id or previous.dry_run != body.dry_run:
            raise HTTPException(409, "IDEMPOTENCY_ARGUMENT_MISMATCH")
        return run_record(db, previous)
    run = WorkflowRun(
        project_id=scope[0].id,
        user_id=session.user_id,
        workflow_version_id=version.id,
        dry_run=body.dry_run,
        idempotency_key=body.idempotency_key,
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "CONCURRENT_RUN_RETRY_SAME_KEY") from None
    return drive(db, run, scope, session, run.revision, initial=True)


@router.get("/workflow-runs")
def runs(
    summary: bool = False,
    scope=Depends(project_scope),
    session=Depends(identity),
    db=Depends(database),
):
    require_writer(scope)
    filters = (
        WorkflowRun.project_id == scope[0].id,
        WorkflowRun.user_id == session.user_id,
    )
    if summary:
        columns = (
            WorkflowRun.id,
            WorkflowRun.state,
            WorkflowRun.dry_run,
            WorkflowRun.cursor,
            WorkflowRun.revision,
        )
        return {
            "items": [
                dict(row)
                for row in db.execute(select(*columns).where(*filters).limit(50)).mappings()
            ]
        }
    return {
        "items": [
            run_record(db, run) for run in db.scalars(select(WorkflowRun).where(*filters).limit(50))
        ]
    }


@router.get("/workflow-runs/{run_id}")
def get_run(
    run_id: str, scope=Depends(project_scope), session=Depends(identity), db=Depends(database)
):
    require_writer(scope)
    return run_record(db, own_run(db, run_id, scope[0].id, session.user_id))


@router.post("/workflow-runs/{run_id}/resume")
def resume(
    run_id: str,
    body: ResumeRun,
    scope=Depends(project_scope),
    session=Depends(identity),
    db=Depends(database),
):
    require_writer(scope)
    run = own_run(db, run_id, scope[0].id, session.user_id)
    if body.recover and (body.value is not None or body.approve):
        raise HTTPException(422, "RECOVERY_CANNOT_INCLUDE_INPUT_OR_APPROVAL")
    return drive(
        db, run, scope, session, body.revision, body.value, body.approve, initial=body.recover
    )


@router.post("/workflow-runs/{run_id}/cancel")
def cancel(
    run_id: str,
    body: ResumeRun,
    scope=Depends(project_scope),
    session=Depends(identity),
    db=Depends(database),
):
    require_writer(scope)
    run = own_run(db, run_id, scope[0].id, session.user_id)
    changed = db.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.id == run.id,
            WorkflowRun.revision == body.revision,
            WorkflowRun.state.in_(["waiting", "awaiting_confirmation"]),
        )
        .values(state="cancelled", revision=WorkflowRun.revision + 1)
        .returning(WorkflowRun.id)
    ).scalar_one_or_none()
    if not changed:
        raise HTTPException(409, "WORKFLOW_NOT_CANCELLABLE_REFRESH")
    operation_id = json.loads(run.variables).get("_operation")
    if operation_id:
        db.execute(
            update(Operation)
            .where(
                Operation.id == operation_id,
                Operation.user_id == session.user_id,
                Operation.project_id == scope[0].id,
                Operation.state == "awaiting_confirmation",
            )
            .values(state="cancelled")
        )
    db.commit()
    return run_record(db, run)
