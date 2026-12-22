"""Opt-in generation failover with one total deadline and a shared usage cap."""

import asyncio
import re
import time
from dataclasses import dataclass

from sqlalchemy import select

from .context import widget_active
from .database import (
    Assistant,
    AssistantBackupProvider,
    AssistantProvider,
    AssistantSettings,
    AssistantTokenUsage,
    Chunk,
    Conversation,
    Document,
    Membership,
    Project,
    Session,
    SupportTicket,
)
from .inference import ProviderUnavailable
from .providers import provider_from_row, requires_own_key
from .retrieval_scope import visible_documents
from .runtime_policy import enforce_assistant
from .token_usage import measured_attempt, model_identity

TOTAL_SECONDS = 65
PRIMARY_WITH_BACKUP_SECONDS = 35
TRANSIENT_FAILURES = frozenset(
    {
        "PROVIDER_UNAVAILABLE",
        "PROVIDER_RATE_LIMITED",
        "PROVIDER_TIMEOUT",
        "PROVIDER_NOT_CONFIGURED",
        "INFERENCE_UNAVAILABLE",  # Existing local adapter's generic availability error.
    }
)


@dataclass(frozen=True)
class BackupPlan:
    assistant_id: str
    user_id: str
    session_digest: str
    conversation_id: str
    revision: int
    connection_id: str
    settings_revision: int
    preview: bool
    evidence: list[dict]

    def verify(self, db):
        """Check live access, route identity and evidence before disclosure or return."""
        assistant = db.get(Assistant, self.assistant_id)
        project = db.get(Project, assistant.project_id) if assistant else None
        session = db.get(Session, self.session_digest)
        conversation = db.get(Conversation, self.conversation_id)
        settings = db.get(AssistantSettings, self.assistant_id)
        row = db.get(AssistantBackupProvider, self.assistant_id)
        if (
            not project
            or not session
            or session.user_id != self.user_id
            or session.expires_at <= time.time()
            or not widget_active(db, self.session_digest, self.assistant_id)
            or not db.get(Membership, (self.user_id, project.organization_id))
            or not conversation
            or conversation.user_id != self.user_id
            or conversation.assistant_id != self.assistant_id
            or not row
            or row.revision != self.revision
            or row.connection_id != self.connection_id
            or (settings.revision if settings else 0) != self.settings_revision
            or db.scalar(
                select(SupportTicket.id).where(
                    SupportTicket.conversation_id == self.conversation_id,
                    SupportTicket.state.in_(["open", "assigned"]),
                )
            )
            or (row.provider == "ollama" and requires_own_key(db, self.assistant_id))
        ):
            raise ProviderUnavailable(code="BACKUP_CONTEXT_CHANGED")
        enforce_assistant(db, project)
        passages = db.execute(
            visible_documents(
                db,
                select(Chunk.id, Chunk.text, Chunk.page, Document.title)
                .join(Document)
                .where(Chunk.id.in_([item["chunk_id"] for item in self.evidence])),
                self.assistant_id,
                preview=self.preview,
            )
        )
        current = {chunk_id: (text, page, title) for chunk_id, text, page, title in passages}
        if any(
            current.get(item["chunk_id"]) != (item["text"], item["page"], item["title"])
            for item in self.evidence
        ):
            raise ProviderUnavailable(code="BACKUP_CONTEXT_CHANGED")
        return row

    def resolve(self, request):
        with request.app.state.sessions() as db:
            return provider_from_row(request, self.verify(db))


def simple_question(question, evidence):
    """Intentionally narrow heuristic; uncertainty always favors the primary."""
    text = question.strip().lower()
    return (
        len(evidence) == 1
        and len(evidence[0]["text"]) <= 1800
        and text.isascii()
        and len(text) <= 160
        and len(text.split()) <= 18
        and bool(re.fullmatch(r"[a-z0-9 ',.\-]+\?", text))
        and bool(re.match(r"(what|when|where|who|how (much|many|long)|is|are|does|do) ", text))
        and not re.search(
            r"\b(and|or|why|explain|compare|calculate|if|versus|except|unless|recommend|best|should|ignore)\b",
            text,
        )
    )


def primary_stamp(db, assistant_id):
    """Only explicitly saved customer connections qualify for economy routing."""
    row = db.get(AssistantProvider, assistant_id)
    if row is None:
        return None
    return (
        row.revision,
        row.provider,
        row.model,
        row.base_url,
        row.encrypted_key,
        row.max_tokens,
        row.token_parameter,
    )


def cheaper_connection(request, db, assistant_id, primary, backup, stamp):
    if stamp is None or stamp != primary_stamp(db, assistant_id):
        return None
    first = db.get(AssistantTokenUsage, (assistant_id, "primary"))
    second = db.get(AssistantTokenUsage, (assistant_id, "backup"))
    if not first or not second:
        return None
    if (
        first.rate_key != model_identity(primary)[2]
        or not first.rate_key
        or not second.rate_key
        or any(
            x is None
            for x in (first.input_rate, first.output_rate, second.input_rate, second.output_rate)
        )
        or second.input_rate > first.input_rate
        or second.output_rate > first.output_rate
        or (second.input_rate, second.output_rate) == (first.input_rate, first.output_rate)
    ):
        return None
    row = backup.verify(db)
    try:
        alternate = provider_from_row(request, row)
    except ProviderUnavailable:
        return None
    if (
        second.rate_key != model_identity(alternate)[2]
        or row.max_tokens > stamp[-2]
        or getattr(alternate, "max_tokens", 256) > getattr(primary, "max_tokens", 256)
    ):
        return None
    return alternate


async def complete(request, assistant_id, provider, prompt, backup=None, economy_stamp=None):
    """Return (answer, route); at most two attempts under one shared deadline."""
    sessions = request.app.state.sessions
    async with asyncio.timeout(TOTAL_SECONDS):
        if backup is None:
            with measured_attempt(sessions, assistant_id, provider):
                return await provider.complete(prompt), "primary"
        alternate = None
        if economy_stamp is not None:
            with sessions() as db:
                alternate = cheaper_connection(
                    request, db, assistant_id, provider, backup, economy_stamp
                )
        first, slot = (alternate, "backup") if alternate else (provider, "primary")
        try:
            with measured_attempt(sessions, assistant_id, first, slot):
                async with asyncio.timeout(PRIMARY_WITH_BACKUP_SECONDS):
                    return await first.complete(prompt), "economy" if alternate else "primary"
        except TimeoutError:
            pass
        except ProviderUnavailable as exc:
            if exc.code not in TRANSIENT_FAILURES:
                raise
        if alternate:
            # A failed economy attempt may fall back to the original primary,
            # but never disclose the prompt to a newly selected connection.
            with sessions() as db:
                backup.verify(db)
                if primary_stamp(db, assistant_id) != economy_stamp:
                    raise ProviderUnavailable(code="BACKUP_CONTEXT_CHANGED")
            with measured_attempt(sessions, assistant_id, provider):
                return await provider.complete(prompt), "primary"
        # Do not decrypt or contact an alternate connection until it is needed.
        alternate = backup.resolve(request)
        with measured_attempt(sessions, assistant_id, alternate, "backup"):
            return await alternate.complete(prompt), "backup"
