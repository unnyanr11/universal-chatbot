"""Public conversation workflows with bounded, local intent routing."""

import json
import time
from collections import OrderedDict
from threading import Lock
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import JSON, cast, delete, func, select, update
from sqlalchemy.exc import IntegrityError

from .database import (
    AssistantSettings,
    AssistantVersion,
    Conversation,
    ConversationWorkflow,
    Message,
    SupportTicket,
    Workflow,
    WorkflowVersion,
)
from .intent_matching import match_trigger, normalized

MAX_RESPONSE = 12_000
TTL = 1800
PUBLIC_NODES = {"collect", "validate", "branch", "message", "set_variable", "end"}


# Cache only immutable, published routing rules. A fresh publication number
# is read from the database every time; no visitor or conversation data is cached.
_route_cache = OrderedDict()
_cache_lock = Lock()
CACHE_LIMIT = 256


class Trigger(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    phrase: str = Field(min_length=1, max_length=120)
    workflow_id: str = Field(min_length=1, max_length=100)
    version: int = Field(ge=1)
    matching: Literal["exact", "intent"] = "exact"
    aliases: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("aliases")
    @classmethod
    def valid_aliases(cls, values):
        return [cls.valid_phrase(value.strip()) for value in values if value.strip()]

    @field_validator("phrase")
    @classmethod
    def valid_phrase(cls, value):
        if not normalized(value) or normalized(value) == "/cancel" or len(value) > 120:
            raise ValueError("Choose a nonempty phrase other than /cancel")
        return value


def definition_for(row):
    # Lazy import avoids a circular dependency through knowledge retrieval.
    from .workflows import Definition

    return Definition.model_validate_json(row.definition)


def allowed_definition(definition, public_connections=()):
    nodes = definition.nodes
    if all(node.type in PUBLIC_NODES for node in nodes):
        return True
    return (
        nodes[0].type == "rest_lookup"
        and set(nodes[0].arguments) == {"connection_id"}
        and nodes[0].arguments["connection_id"] in public_connections
        and all(node.type in PUBLIC_NODES - {"collect"} for node in nodes[1:])
    )


def validate_triggers(db, project_id, triggers):
    from .workflows import check_definition

    phrases = set()
    for trigger in triggers:
        for text in [trigger.phrase, *trigger.aliases]:
            phrase = normalized(text)
            if phrase in phrases:
                raise HTTPException(422, "DUPLICATE_WORKFLOW_TRIGGER")
            phrases.add(phrase)
        row = version_for(db, project_id, trigger.workflow_id, trigger.version)
        if not row:
            raise HTTPException(422, "WORKFLOW_VERSION_NOT_FOUND")
        definition = definition_for(row)
        if not allowed_definition(definition):
            from .public_lookups import approved

            if trigger.matching != "exact" or not allowed_definition(
                definition, approved(db, project_id)
            ):
                raise HTTPException(422, "WORKFLOW_NOT_CHAT_COMPATIBLE")
        check_definition(definition)


def version_for(db, project_id, workflow_id, number):
    return db.scalar(
        select(WorkflowVersion)
        .join(Workflow)
        .where(
            Workflow.project_id == project_id,
            Workflow.id == workflow_id,
            WorkflowVersion.number == number,
        )
    )


def json_path(db, column, *keys):
    """Project only the needed JSON field; never transfer the knowledge manifest."""
    if db.bind.dialect.name == "postgresql":
        expression = cast(column, JSON)
        for key in keys:
            expression = expression[key]
        return expression
    return func.json_extract(column, "$." + ".".join(keys))


def config_for(db, assistant_id, preview, *, lock=False):
    if preview:
        statement = select(
            AssistantSettings.revision,
            json_path(db, AssistantSettings.configuration, "workflow_triggers"),
        ).where(AssistantSettings.assistant_id == assistant_id)
        if lock:
            statement = statement.with_for_update(read=True)
        row = db.execute(statement).one_or_none()
        if not row:
            return 0, []
        raw = row[1]
        return row[0], json.loads(raw) if isinstance(raw, str) else raw or []
    statement = select(AssistantSettings.published_version).where(
        AssistantSettings.assistant_id == assistant_id
    )
    if lock:
        statement = statement.with_for_update(read=True)
    publication = db.scalar(statement)
    if not publication:
        return 0, []
    key = (db.bind, assistant_id, publication)
    with _cache_lock:
        if key in _route_cache:
            _route_cache.move_to_end(key)
            return publication, _route_cache[key]
    raw = db.scalar(
        select(
            json_path(db, AssistantVersion.configuration, "configuration", "workflow_triggers")
        ).where(
            AssistantVersion.assistant_id == assistant_id,
            AssistantVersion.number == publication,
        )
    )
    triggers = json.loads(raw) if isinstance(raw, str) else raw or []
    with _cache_lock:
        _route_cache[key] = triggers
        _route_cache.move_to_end(key)
        if len(_route_cache) > CACHE_LIMIT:
            _route_cache.popitem(last=False)
    return publication, triggers


def persist_reply(db, conversation_id, text, answer):
    db.add(Message(conversation_id=conversation_id, role="user", text=text))
    message = Message(conversation_id=conversation_id, role="assistant", text=answer)
    db.add(message)
    db.flush()
    payload = {
        "conversation_id": conversation_id,
        "message_id": message.id,
        "text": answer,
        "citations": [],
        "mode": "workflow",
        "generation_streaming": False,
    }
    db.commit()
    return payload


def clear_state(db, state):
    changed = db.execute(
        delete(ConversationWorkflow).where(
            ConversationWorkflow.conversation_id == state.conversation_id,
            ConversationWorkflow.revision == state.revision,
        )
    ).rowcount
    if not changed:
        raise HTTPException(409, "WORKFLOW_CHANGED_RETRY")


def prompt(node):
    suffix = {"string": "", "integer": " (Enter a whole number.)", "boolean": " (Reply yes or no.)"}
    return (
        (node.label or "Please provide " + node.key)
        + suffix[node.value_type]
        + "\nType /cancel to exit this workflow."
    )


def parse_input(node, text):
    if node.value_type == "boolean":
        word = normalized(text)
        if word in {"yes", "true", "no", "false"}:
            return word in {"yes", "true"}
        raise ValueError("Please reply yes or no.")
    if node.value_type == "integer":
        if len(text) <= 16:
            try:
                return int(text)
            except ValueError:
                pass
        raise ValueError("Please enter a whole number (up to 16 characters).")
    return text


def evaluate(definition, cursor, variables, text=None):
    """No writes, no model calls, no external tools. Return answer and next cursor."""
    from .workflows import resolve_arguments

    lines = []
    if text is not None:
        node = definition.nodes[cursor]
        if node.type != "collect":
            raise ValueError("Invalid workflow state")
        try:
            variables[node.key] = parse_input(node, text)
        except ValueError as exc:
            return str(exc) + "\n\n" + prompt(node), cursor
        cursor = node.next_index(cursor)
    for _ in range(30):
        node = definition.nodes[cursor]
        if node.type == "end":
            return "\n\n".join(lines) or "Workflow complete. How else can I help?", None
        if node.type == "collect":
            lines.append(prompt(node))
            return "\n\n".join(lines), cursor
        if node.type in {"branch", "validate"}:
            value = variables.get(node.key)
            matched = type(value) is type(node.equals) and value == node.equals
            if node.type == "validate" and not matched:
                return "\n\n".join(
                    lines
                    + [
                        "That response did not meet the required condition. Workflow ended; you can start again."
                    ]
                ), None
            cursor = node.next_index(cursor, matched)
            continue
        if node.type not in {"message", "set_variable"}:
            raise ValueError("Unsupported chat step")
        value = resolve_arguments(node.arguments, variables)["value"]
        if type(value) not in {str, int, bool}:
            raise ValueError("Invalid scalar")
        variables[node.key] = value
        if node.type == "message":
            lines.append(str(value))
        if sum(map(len, lines)) + 2 * len(lines) > MAX_RESPONSE:
            raise ValueError("Response budget exceeded")
        cursor = node.next_index(cursor)
    raise ValueError("Step budget exceeded")


async def route(db, scope, conversation_id, text, *, preview=False, new=False, session_digest=None):
    """Return None for ordinary chat; for a match, atomically save state and transcript."""
    assistant = scope[0]
    assistant_id, project_id = assistant.id, assistant.project_id
    command = normalized(text)
    state = None if new else db.get(ConversationWorkflow, conversation_id)
    # Read the immutable published manifest, never the unpublished draft for visitors.
    publication, triggers = config_for(db, assistant.id, preview)
    match = match_trigger(triggers, text)
    if not state and not match:
        return None

    # Serialize short deterministic operations per conversation on PostgreSQL.
    # CAS / unique-key protection also covers SQLite and stale workers.
    if not db.get(Conversation, conversation_id, with_for_update=True, populate_existing=True):
        raise HTTPException(404, "CONVERSATION_NOT_FOUND")
    state = db.get(ConversationWorkflow, conversation_id, populate_existing=True)
    publication, triggers = config_for(db, assistant.id, preview, lock=True)
    match = match_trigger(triggers, text)
    handoff = db.scalar(
        select(SupportTicket.id).where(
            SupportTicket.conversation_id == conversation_id,
            SupportTicket.state.in_(["open", "assigned"]),
        )
    )
    if handoff:
        if state:
            clear_state(db, state)
        return persist_reply(
            db, conversation_id, text, "Automated replies paused for human support."
        )
    now = int(time.time())
    if state and (
        state.publication != publication or state.preview != preview or state.expires_at <= now
    ):
        clear_state(db, state)
        return persist_reply(
            db,
            conversation_id,
            text,
            "This workflow has expired or changed. Send the original starting phrase to restart.",
        )
    if state and command == "/cancel":
        clear_state(db, state)
        return persist_reply(db, conversation_id, text, "Workflow cancelled. How else can I help?")
    if not state and not match:
        return None
    if state:
        row = db.scalar(
            select(WorkflowVersion)
            .join(Workflow)
            .where(
                WorkflowVersion.id == state.workflow_version_id,
                Workflow.project_id == assistant.project_id,
            )
        )
        variables, cursor = json.loads(state.variables), state.cursor
    else:
        row = version_for(db, assistant.project_id, match["workflow_id"], match["version"])
        variables, cursor = {}, 0
    try:
        if not row:
            raise ValueError("Missing workflow")
        definition = definition_for(row)
        if not allowed_definition(definition):
            from .public_lookups import approved, fingerprint, read

            connections = approved(db, project_id)
            if (
                state
                or not match
                or match.get("matching", "exact") != "exact"
                or not allowed_definition(definition, connections)
            ):
                raise ValueError("Unsupported chat graph")
            node = definition.nodes[0]
            connection = connections[node.arguments["connection_id"]]
            original_fingerprint = fingerprint(connection)
            try:
                value, released = await read(db, connection)
            except HTTPException:
                value, released = None, False
            if released:
                # Publication, support takeover, session revocation, and
                # conversation changes must be checked again after network I/O.
                db.expire_all()
                if not db.get(
                    Conversation, conversation_id, with_for_update=True, populate_existing=True
                ):
                    raise HTTPException(404, "CONVERSATION_NOT_FOUND")
                from .context import widget_active
                from .database import Session

                current = db.get(Session, session_digest) if session_digest else None
                if session_digest and (
                    not current
                    or current.expires_at <= time.time()
                    or not widget_active(db, session_digest, assistant_id)
                ):
                    raise HTTPException(401, "SESSION_INVALID")
                fresh_publication, fresh_triggers = config_for(db, assistant_id, preview, lock=True)
                if (
                    fresh_publication != publication
                    or match_trigger(fresh_triggers, text) != match
                    or db.get(ConversationWorkflow, conversation_id, populate_existing=True)
                    is not None
                ):
                    raise HTTPException(409, "WORKFLOW_CHANGED_RETRY")
                if db.scalar(
                    select(SupportTicket.id).where(
                        SupportTicket.conversation_id == conversation_id,
                        SupportTicket.state.in_(["open", "assigned"]),
                    )
                ):
                    return persist_reply(
                        db, conversation_id, text, "Automated replies paused for human support."
                    )
                fresh = approved(db, project_id).get(connection.id)
                if fresh is None or fingerprint(fresh) != original_fingerprint:
                    value = None
            if value is None:
                return persist_reply(
                    db,
                    conversation_id,
                    text,
                    "Live information is temporarily unavailable. Please try again later or contact the business.",
                )
            variables[node.key] = value
            cursor = node.next_index(0)
        answer, next_cursor = evaluate(definition, cursor, variables, text if state else None)
        if len(answer) > MAX_RESPONSE or len(json.dumps(variables)) > 160_000:
            raise ValueError("Workflow budget exceeded")
    except (ValueError, KeyError, IndexError):
        answer, next_cursor = (
            "This workflow could not continue. Please contact the business or send another question.",
            None,
        )
    if next_cursor is None:
        if state:
            clear_state(db, state)
    elif state:
        changed = db.execute(
            update(ConversationWorkflow)
            .where(
                ConversationWorkflow.conversation_id == conversation_id,
                ConversationWorkflow.revision == state.revision,
            )
            .values(
                cursor=next_cursor,
                variables=json.dumps(variables),
                revision=state.revision + 1,
                expires_at=now + TTL,
            )
        ).rowcount
        if not changed:
            raise HTTPException(409, "WORKFLOW_CHANGED_RETRY")
    else:
        db.add(
            ConversationWorkflow(
                conversation_id=conversation_id,
                workflow_version_id=row.id,
                publication=publication,
                preview=preview,
                cursor=next_cursor,
                variables=json.dumps(variables),
                expires_at=now + TTL,
            )
        )
    try:
        return persist_reply(db, conversation_id, text, answer)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "WORKFLOW_CHANGED_RETRY") from None
