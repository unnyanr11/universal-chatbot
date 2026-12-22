"""Exact-phrase public conversation workflows, with bounded read-only execution."""

import json
import time

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, select, update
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

MAX_RESPONSE = 12_000
TTL = 1800
PUBLIC_NODES = {"collect", "validate", "branch", "message", "set_variable", "end"}


def normalized(text: str) -> str:
    return " ".join(text.casefold().split())


class Trigger(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    phrase: str = Field(min_length=1, max_length=120)
    workflow_id: str = Field(min_length=1, max_length=100)
    version: int = Field(ge=1)

    @field_validator("phrase")
    @classmethod
    def valid_phrase(cls, value):
        if not normalized(value) or normalized(value) == "/cancel":
            raise ValueError("Choose a nonempty phrase other than /cancel")
        return value


def definition_for(row):
    # Lazy import avoids a circular dependency through knowledge retrieval.
    from .workflows import Definition

    return Definition.model_validate_json(row.definition)


def allowed_definition(definition):
    return all(node.type in PUBLIC_NODES for node in definition.nodes)


def validate_triggers(db, project_id, triggers):
    from .workflows import check_definition

    phrases = set()
    for trigger in triggers:
        phrase = normalized(trigger.phrase)
        if phrase in phrases:
            raise HTTPException(422, "DUPLICATE_WORKFLOW_TRIGGER")
        phrases.add(phrase)
        row = version_for(db, project_id, trigger.workflow_id, trigger.version)
        if not row:
            raise HTTPException(422, "WORKFLOW_VERSION_NOT_FOUND")
        definition = definition_for(row)
        if not allowed_definition(definition):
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


def config_for(db, assistant_id, preview, *, lock=False):
    settings = db.get(
        AssistantSettings,
        assistant_id,
        with_for_update={"read": True} if lock else None,
        populate_existing=lock,
    )
    if not settings:
        return 0, []
    if preview:
        return settings.revision, json.loads(settings.configuration).get("workflow_triggers", [])
    if not settings.published_version:
        return 0, []
    version = db.scalar(
        select(AssistantVersion).where(
            AssistantVersion.assistant_id == assistant_id,
            AssistantVersion.number == settings.published_version,
        )
    )
    return settings.published_version, (
        json.loads(version.configuration)["configuration"].get("workflow_triggers", [])
        if version
        else []
    )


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


def route(db, scope, conversation_id, text, *, preview=False):
    """Return None for ordinary chat; for a match, atomically save state and transcript."""
    assistant = scope[0]
    command = normalized(text)
    state = db.get(ConversationWorkflow, conversation_id)
    # Read the immutable published manifest, never the unpublished draft for visitors.
    publication, triggers = config_for(db, assistant.id, preview)
    match = next((t for t in triggers if normalized(t["phrase"]) == command), None)
    if not state and not match:
        return None

    # Serialize short deterministic operations per conversation on PostgreSQL.
    # CAS / unique-key protection also covers SQLite and stale workers.
    if not db.get(Conversation, conversation_id, with_for_update=True, populate_existing=True):
        raise HTTPException(404, "CONVERSATION_NOT_FOUND")
    state = db.get(ConversationWorkflow, conversation_id, populate_existing=True)
    publication, triggers = config_for(db, assistant.id, preview, lock=True)
    match = next((t for t in triggers if normalized(t["phrase"]) == command), None)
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
            raise ValueError("Unsupported chat graph")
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
