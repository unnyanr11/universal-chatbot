"""Small relational schema shared by native SQLite and Compose PostgreSQL."""

import math
import os
import time
from uuid import uuid4

from sqlalchemy import BigInteger, ForeignKey, Index, String, UniqueConstraint, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import NullPool


def identifier():
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str]


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    name: Mapped[str]


class PublicAccount(Base):
    __tablename__ = "public_accounts"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    subject: Mapped[str] = mapped_column(String(100), unique=True)


class PublicWorkspace(Base):
    __tablename__ = "public_workspaces"
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), primary_key=True)


class Membership(Base):
    __tablename__ = "memberships"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    role: Mapped[str]


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("id", "organization_id"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str]
    environment: Mapped[str] = mapped_column(default="development")


class Assistant(Base):
    __tablename__ = "assistants"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str]
    welcome_message: Mapped[str]
    version: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(default="draft")


class Session(Base):
    __tablename__ = "sessions"
    digest: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[int] = mapped_column(default=lambda: int(time.time()) + 3600)


class LoginWindow(Base):
    __tablename__ = "login_windows"
    key: Mapped[str] = mapped_column(primary_key=True)
    attempts: Mapped[int]


def environment_database_url():
    return os.getenv("SUPABASE_DATABASE_URL") or os.getenv(
        "DATABASE_URL", "sqlite:///./assistant.db"
    )


def is_supabase_database(url):
    host = (make_url(url).host or "").lower()
    return host.endswith((".supabase.co", ".pooler.supabase.com"))


def connect(url):
    parsed = make_url(url)
    if parsed.drivername in {"postgres", "postgresql"}:
        url = parsed.set(drivername="postgresql+psycopg")
    if os.getenv("VERCEL") == "1" and parsed.get_backend_name() not in {"postgres", "postgresql"}:
        raise RuntimeError("Vercel requires a persistent PostgreSQL DATABASE_URL")
    options = {}
    if is_supabase_database(url):
        # Supavisor owns the pool; transaction mode cannot retain prepared statements.
        options = {"poolclass": NullPool, "connect_args": {"prepare_threshold": None}}
        if "sslmode" not in parsed.query:
            options["connect_args"]["sslmode"] = "require"
    engine = create_engine(url, pool_pre_ping=True, **options)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.create_function("bm25_ln", 1, math.log, deterministic=True)

    return engine, sessionmaker(engine, expire_on_commit=False)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("assistant_id", "content_hash"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), index=True)
    title: Mapped[str]
    content_hash: Mapped[str]
    content: Mapped[bytes] = mapped_column(deferred=True)
    kind: Mapped[str]
    status: Mapped[str] = mapped_column(default="queued")
    error: Mapped[str] = mapped_column(default="")
    created_at: Mapped[int] = mapped_column(default=lambda: int(time.time()))


class Chunk(Base):
    __tablename__ = "chunks"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    ordinal: Mapped[int]
    page: Mapped[int]
    text: Mapped[str]


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), unique=True)
    state: Mapped[str] = mapped_column(default="queued")
    attempts: Mapped[int] = mapped_column(default=0)
    lease_until: Mapped[int] = mapped_column(default=0)
    lease_token: Mapped[str] = mapped_column(default="")


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[int] = mapped_column(default=lambda: int(time.time()))


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    role: Mapped[str]
    text: Mapped[str]
    # Citations resolve live; deleted source text is never copied into metadata.
    citation_ids: Mapped[str] = mapped_column(default="[]")
    created_at: Mapped[float] = mapped_column(default=time.time)


class AnswerFeedback(Base):
    __tablename__ = "answer_feedback"
    message_id: Mapped[str] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    helpful: Mapped[bool]
    created_at: Mapped[int] = mapped_column(default=lambda: int(time.time()))


class KnowledgeGapSample(Base):
    """Consent-linked references only; question and answer text stay in messages."""

    __tablename__ = "knowledge_gap_samples"
    __table_args__ = (Index("ix_gap_assistant_expiry", "assistant_id", "expires_at"),)
    answer_id: Mapped[str] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    question_id: Mapped[str] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(default="")
    expires_at: Mapped[int] = mapped_column(index=True)


class Service(Base):
    __tablename__ = "services"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str]
    duration_minutes: Mapped[int] = mapped_column(default=30)
    timezone: Mapped[str] = mapped_column(default="Asia/Kolkata")
    location: Mapped[str] = mapped_column(default="Demo service desk")


class Slot(Base):
    __tablename__ = "slots"
    __table_args__ = (UniqueConstraint("service_id", "start_at"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    service_id: Mapped[str] = mapped_column(ForeignKey("services.id"), index=True)
    start_at: Mapped[int]
    end_at: Mapped[int]


class Booking(Base):
    __tablename__ = "bookings"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    slot_id: Mapped[str] = mapped_column(ForeignKey("slots.id"))
    status: Mapped[str] = mapped_column(default="confirmed")
    version: Mapped[int] = mapped_column(default=1)


class Reservation(Base):
    __tablename__ = "reservations"
    # Database uniqueness enforces last-slot capacity, across workers/processes.
    slot_id: Mapped[str] = mapped_column(ForeignKey("slots.id"), primary_key=True)
    booking_id: Mapped[str] = mapped_column(ForeignKey("bookings.id"), unique=True)


class Operation(Base):
    __tablename__ = "operations"
    __table_args__ = (UniqueConstraint("user_id", "project_id", "idempotency_key"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    idempotency_key: Mapped[str]
    kind: Mapped[str]
    slot_id: Mapped[str] = mapped_column(default="")
    booking_id: Mapped[str] = mapped_column(default="")
    booking_version: Mapped[int] = mapped_column(default=0)
    state: Mapped[str] = mapped_column(default="awaiting_confirmation")
    expires_at: Mapped[int] = mapped_column(default=lambda: int(time.time()) + 600)
    error: Mapped[str] = mapped_column(default="")


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (UniqueConstraint("booking_id", "version"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    booking_id: Mapped[str] = mapped_column(ForeignKey("bookings.id"), index=True)
    version: Mapped[int]
    due_at: Mapped[int]
    status: Mapped[str] = mapped_column(default="scheduled")


class AssistantVersion(Base):
    __tablename__ = "assistant_versions"
    __table_args__ = (UniqueConstraint("assistant_id", "number"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), index=True)
    number: Mapped[int]
    configuration: Mapped[str]
    published_at: Mapped[int] = mapped_column(default=lambda: int(time.time()))


class AssistantSettings(Base):
    __tablename__ = "assistant_settings"
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), primary_key=True)
    configuration: Mapped[str] = mapped_column(default="{}")
    revision: Mapped[int] = mapped_column(default=1)
    published_version: Mapped[int] = mapped_column(default=0)


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), unique=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    subject: Mapped[str]
    state: Mapped[str] = mapped_column(default="open")
    assigned_to: Mapped[str] = mapped_column(default="")
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[int] = mapped_column(default=lambda: int(time.time()))


class SupportNote(Base):
    __tablename__ = "support_notes"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    ticket_id: Mapped[str] = mapped_column(ForeignKey("support_tickets.id"), index=True)
    author_id: Mapped[str]
    text: Mapped[str]
    created_at: Mapped[float] = mapped_column(default=time.time)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    actor_id: Mapped[str]
    kind: Mapped[str]
    object_id: Mapped[str]
    created_at: Mapped[int] = mapped_column(default=lambda: int(time.time()))


class UserMemory(Base):
    __tablename__ = "user_memories"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    text: Mapped[str]
    expires_at: Mapped[int]
    created_at: Mapped[int] = mapped_column(default=lambda: int(time.time()))


class Workflow(Base):
    __tablename__ = "workflows"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str]
    created_at: Mapped[int] = mapped_column(default=lambda: int(time.time()))


class WorkflowVersion(Base):
    __tablename__ = "workflow_versions"
    __table_args__ = (UniqueConstraint("workflow_id", "number"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflows.id"), index=True)
    number: Mapped[int]
    definition: Mapped[str]


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (UniqueConstraint("project_id", "user_id", "idempotency_key"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    workflow_version_id: Mapped[str] = mapped_column(ForeignKey("workflow_versions.id"))
    idempotency_key: Mapped[str]
    state: Mapped[str] = mapped_column(default="waiting")
    cursor: Mapped[int] = mapped_column(default=0)
    variables: Mapped[str] = mapped_column(default="{}")
    trace: Mapped[str] = mapped_column(default="[]")
    revision: Mapped[int] = mapped_column(default=1)
    dry_run: Mapped[bool] = mapped_column(default=True)
    lease_until: Mapped[int] = mapped_column(default=0)


class ConversationWorkflow(Base):
    """One short-lived state record per conversation; never shared across visitors."""

    __tablename__ = "conversation_workflows"
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    workflow_version_id: Mapped[str] = mapped_column(ForeignKey("workflow_versions.id"), index=True)
    publication: Mapped[int]
    preview: Mapped[bool]
    cursor: Mapped[int]
    variables: Mapped[str]
    revision: Mapped[int] = mapped_column(default=1)
    expires_at: Mapped[int] = mapped_column(index=True)


class EmbeddingPayload(Base):
    """One customer-runtime vector per assistant, model and exact passage identity."""

    __tablename__ = "embedding_payloads"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), index=True)
    model: Mapped[str]
    vector: Mapped[str]


class Embedding(Base):
    __tablename__ = "embeddings"
    __table_args__ = (UniqueConstraint("chunk_id", "model"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    chunk_id: Mapped[str] = mapped_column(ForeignKey("chunks.id"), index=True)
    model: Mapped[str]
    vector: Mapped[str]
    payload_id: Mapped[str | None] = mapped_column(
        ForeignKey("embedding_payloads.id"), index=True, nullable=True
    )


class Invitation(Base):
    __tablename__ = "invitations"
    digest: Mapped[str] = mapped_column(primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    email: Mapped[str]
    role: Mapped[str]
    expires_at: Mapped[int]
    consumed: Mapped[bool] = mapped_column(default=False)


class Staff(Base):
    __tablename__ = "staff"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str]


class ServicePolicy(Base):
    __tablename__ = "service_policies"
    service_id: Mapped[str] = mapped_column(ForeignKey("services.id"), primary_key=True)
    staff_id: Mapped[str] = mapped_column(ForeignKey("staff.id"))
    configuration: Mapped[str]
    revision: Mapped[int] = mapped_column(default=1)


class SlotResource(Base):
    __tablename__ = "slot_resources"
    slot_id: Mapped[str] = mapped_column(ForeignKey("slots.id"), primary_key=True)
    staff_id: Mapped[str] = mapped_column(ForeignKey("staff.id"), index=True)
    policy_revision: Mapped[int]


class ResourceReservation(Base):
    __tablename__ = "resource_reservations"
    booking_id: Mapped[str] = mapped_column(ForeignKey("bookings.id"), primary_key=True)
    staff_id: Mapped[str] = mapped_column(ForeignKey("staff.id"), index=True)
    start_at: Mapped[int]
    end_at: Mapped[int]


class OperationPolicy(Base):
    __tablename__ = "operation_policies"
    operation_id: Mapped[str] = mapped_column(ForeignKey("operations.id"), primary_key=True)
    revision: Mapped[int]
    preview: Mapped[str]


class ChatAction(Base):
    __tablename__ = "chat_actions"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id"), unique=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str]
    operation_id: Mapped[str] = mapped_column(default="")


class AssistantUsage(Base):
    __tablename__ = "assistant_usage"
    assistant_id: Mapped[str] = mapped_column(
        ForeignKey("assistants.id", ondelete="CASCADE"), primary_key=True
    )
    daily_limit: Mapped[int]
    day: Mapped[int]
    attempts: Mapped[int]
    total_attempts: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int]


class AssistantTokenUsage(Base):
    __tablename__ = "assistant_token_usage"
    assistant_id: Mapped[str] = mapped_column(
        ForeignKey("assistants.id", ondelete="CASCADE"), primary_key=True
    )
    slot: Mapped[str] = mapped_column(String(8), primary_key=True)
    day: Mapped[int]
    rate_key: Mapped[str] = mapped_column(default="")
    input_rate: Mapped[int | None]
    output_rate: Mapped[int | None]
    revision: Mapped[int] = mapped_column(default=0)
    today_input_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    today_output_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    today_reported: Mapped[int] = mapped_column(BigInteger, default=0)
    today_unknown: Mapped[int] = mapped_column(BigInteger, default=0)
    today_priced: Mapped[int] = mapped_column(BigInteger, default=0)
    today_cost_nanos: Mapped[int] = mapped_column(BigInteger, default=0)
    total_input_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    total_output_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    total_reported: Mapped[int] = mapped_column(BigInteger, default=0)
    total_unknown: Mapped[int] = mapped_column(BigInteger, default=0)
    total_priced: Mapped[int] = mapped_column(BigInteger, default=0)
    total_cost_nanos: Mapped[int] = mapped_column(BigInteger, default=0)


class ProviderRecord:
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), primary_key=True)
    provider: Mapped[str]
    model: Mapped[str]
    base_url: Mapped[str]
    encrypted_key: Mapped[str] = mapped_column(default="")
    max_tokens: Mapped[int] = mapped_column(default=1024)
    token_parameter: Mapped[str] = mapped_column(default="max_tokens")
    revision: Mapped[int] = mapped_column(default=1)


class AssistantProvider(ProviderRecord, Base):
    __tablename__ = "assistant_providers"


class AssistantBackupProvider(ProviderRecord, Base):
    __tablename__ = "assistant_backup_providers"
    connection_id: Mapped[str] = mapped_column(default=identifier)
    assistant_id: Mapped[str] = mapped_column(
        ForeignKey("assistants.id", ondelete="CASCADE"), primary_key=True
    )


class AssistantIntegration(Base):
    __tablename__ = "assistant_integrations"
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=False)
    lead_capture: Mapped[bool] = mapped_column(default=False)
    support_enabled: Mapped[bool] = mapped_column(default=False)
    bookings_enabled: Mapped[bool] = mapped_column(default=False)
    daily_limit: Mapped[int] = mapped_column(default=100)
    revision: Mapped[int] = mapped_column(default=1)
    identity_secret: Mapped[str] = mapped_column(default="")


class WidgetSession(Base):
    __tablename__ = "widget_sessions"
    digest: Mapped[str] = mapped_column(
        ForeignKey("sessions.digest", ondelete="CASCADE"), primary_key=True
    )
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), index=True)
    revision: Mapped[int]
    verified: Mapped[bool] = mapped_column(default=False)
    preview: Mapped[bool] = mapped_column(default=False)


class VisitorIdentity(Base):
    __tablename__ = "visitor_identities"
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), primary_key=True)
    subject_digest: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))


class IdentityNonce(Base):
    __tablename__ = "identity_nonces"
    digest: Mapped[str] = mapped_column(primary_key=True)
    expires_at: Mapped[int]


class IntegrationCounter(Base):
    __tablename__ = "integration_counters"
    key: Mapped[str] = mapped_column(primary_key=True)
    total: Mapped[int] = mapped_column(default=1)
    expires_at: Mapped[int] = mapped_column(default=lambda: int(time.time()) + 172800)


class WebsiteReview(Base):
    __tablename__ = "website_reviews"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), index=True)
    actor_id: Mapped[str]
    url: Mapped[str]
    title: Mapped[str]
    text: Mapped[str]
    color: Mapped[str]
    font_family: Mapped[str]
    expires_at: Mapped[int]


class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    assistant_id: Mapped[str] = mapped_column(ForeignKey("assistants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str]
    email: Mapped[str]
    message: Mapped[str]
    created_at: Mapped[int] = mapped_column(default=lambda: int(time.time()))


class WebhookEndpoint(Base):
    __tablename__ = "webhook_endpoints"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    url: Mapped[str]
    secret: Mapped[str]
    enabled: Mapped[bool] = mapped_column(default=True)


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    endpoint_id: Mapped[str] = mapped_column(ForeignKey("webhook_endpoints.id"), index=True)
    event: Mapped[str]
    payload: Mapped[str]
    state: Mapped[str] = mapped_column(default="pending")
    attempts: Mapped[int] = mapped_column(default=0)
    due_at: Mapped[int] = mapped_column(default=lambda: int(time.time()))
    lease_until: Mapped[int] = mapped_column(default=0)
    lease_token: Mapped[str] = mapped_column(default="")
    error: Mapped[str] = mapped_column(default="")


class ArchivedDocument(Base):
    """Retired from drafts but retained for published snapshots and citations."""

    __tablename__ = "archived_documents"
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )


class DocumentOrganization(Base):
    """Draft-only labels and immutable text revision lineage."""

    __tablename__ = "document_organization"
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    category: Mapped[str] = mapped_column(default="")
    tags: Mapped[str] = mapped_column(default="[]")
    revision: Mapped[int] = mapped_column(default=1)
    replaces_document_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), unique=True
    )


class WebsiteWatch(Base):
    __tablename__ = "website_watches"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), unique=True
    )
    url: Mapped[str]
    interval_hours: Mapped[int] = mapped_column(default=0)
    next_check: Mapped[int] = mapped_column(default=0, index=True)
    checked_at: Mapped[int] = mapped_column(default=0)
    lease: Mapped[str] = mapped_column(default="")
    state: Mapped[str] = mapped_column(default="disabled")
    pending_text: Mapped[str] = mapped_column(default="", deferred=True)
    pending_title: Mapped[str] = mapped_column(default="")
    pending_hash: Mapped[str] = mapped_column(default="")
    dismissed_hash: Mapped[str] = mapped_column(default="")
    replacement_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), unique=True
    )


class ChunkLexical(Base):
    __tablename__ = "chunk_lexical"
    chunk_id: Mapped[str] = mapped_column(
        ForeignKey("chunks.id", ondelete="CASCADE"), primary_key=True
    )
    length: Mapped[int]
    tokenizer_version: Mapped[int] = mapped_column(default=2, server_default="1")


class ChunkTerm(Base):
    __tablename__ = "chunk_terms"
    term: Mapped[str] = mapped_column(primary_key=True)
    chunk_id: Mapped[str] = mapped_column(
        ForeignKey("chunks.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    frequency: Mapped[int]


class RuntimeConnection(Base):
    """Only a user's runtime location; never a provider key or database credential."""

    __tablename__ = "runtime_connections"
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    url: Mapped[str]


class RuntimeRestrictedAccount(Base):
    """Local accounts originating in a public workspace cannot create trusted tenants."""

    __tablename__ = "runtime_restricted_accounts"
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
