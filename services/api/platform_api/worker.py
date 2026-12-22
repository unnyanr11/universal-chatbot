"""Durable leased ingestion and idempotent in-app reminder delivery."""

import asyncio
import json
import os
import secrets
import subprocess
import sys
import time

from sqlalchemy import and_, delete, or_, select, update

from .database import (
    Booking,
    Chunk,
    Conversation,
    ConversationWorkflow,
    Document,
    Embedding,
    IdentityNonce,
    IntegrationCounter,
    Invitation,
    Job,
    KnowledgeGapSample,
    Reminder,
    Session,
    UserMemory,
    WebsiteReview,
    connect,
    environment_database_url,
)
from .inference import ProviderUnavailable, embed_texts
from .runtime_policy import (
    control_plane_only,
    managed_assistants,
    managed_documents,
    managed_projects,
)


def expire_records(db, now):
    for model in (
        UserMemory,
        Invitation,
        Session,
        WebsiteReview,
        IdentityNonce,
        IntegrationCounter,
    ):
        db.execute(delete(model).where(model.expires_at <= now))


def run_once(sessions, *, maintenance=True):
    now = int(time.time())
    if control_plane_only():
        if maintenance:
            with sessions.begin() as db:
                expire_records(db, now)
        return False
    token = secrets.token_hex(16)
    with sessions.begin() as db:
        if maintenance:
            expire_records(db, now)
            db.execute(
                delete(ConversationWorkflow).where(
                    ConversationWorkflow.expires_at <= now,
                    ConversationWorkflow.conversation_id.in_(
                        select(Conversation.id).where(
                            Conversation.assistant_id.in_(managed_assistants())
                        )
                    ),
                )
            )
            db.execute(
                delete(KnowledgeGapSample).where(
                    KnowledgeGapSample.expires_at <= now,
                    KnowledgeGapSample.assistant_id.in_(managed_assistants()),
                )
            )
            exhausted = list(
                db.scalars(
                    select(Job).where(
                        Job.document_id.in_(managed_documents()),
                        Job.state == "running",
                        Job.lease_until < now,
                        Job.attempts >= 3,
                    )
                )
            )
            for failed in exhausted:
                failed.state = "failed"
                document = db.get(Document, failed.document_id)
                if document:
                    document.status = "failed"
                    document.error = (
                        "Worker retry budget exhausted. Delete and re-upload the source."
                    )
        candidate = db.scalar(
            select(Job.id)
            .where(
                Job.document_id.in_(managed_documents()),
                Job.attempts < 3,
                or_(Job.state == "queued", and_(Job.state == "running", Job.lease_until < now)),
            )
            .order_by(Job.id)
            .limit(1)
        )
        claimed = None
        if candidate:
            claimed = db.execute(
                update(Job)
                .where(
                    Job.id == candidate,
                    Job.document_id.in_(managed_documents()),
                    Job.attempts < 3,
                    or_(Job.state == "queued", and_(Job.state == "running", Job.lease_until < now)),
                )
                .values(
                    state="running",
                    lease_until=now + 60,
                    lease_token=token,
                    attempts=Job.attempts + 1,
                )
                .returning(Job.document_id)
            ).scalar_one_or_none()
        if maintenance:
            db.execute(
                update(Reminder)
                .where(
                    Reminder.booking_id.in_(
                        select(Booking.id).where(Booking.project_id.in_(managed_projects()))
                    ),
                    Reminder.status == "scheduled",
                    Reminder.due_at <= now,
                )
                .values(status="delivered")
            )
    if not claimed:
        return False
    with sessions() as db:
        document = db.get(Document, claimed)
        if not document:
            return True
        data, kind, assistant_id = document.content, document.kind, document.assistant_id
    try:
        result = subprocess.run(
            [sys.executable, "-m", "platform_api.extract", kind],
            input=data,
            capture_output=True,
            timeout=20,
            check=True,
        )
        chunks = json.loads(result.stdout)
        failure = ""
    except (subprocess.SubprocessError, ValueError):
        chunks, failure = (
            [],
            "Extraction failed or exceeded limits; check the file format or OCR availability.",
        )
    embeddings, embedding_warning = [], ""
    model = os.getenv("OLLAMA_EMBED_MODEL", "")
    if model and chunks and not failure and len(chunks) <= 64:
        try:
            # Reuse exact chunks from ready sources within the same assistant and model.
            texts = list(dict.fromkeys(chunk["text"] for chunk in chunks))
            with sessions() as db:
                cached = {
                    text: json.loads(vector)
                    for text, vector in db.execute(
                        select(Chunk.text, Embedding.vector)
                        .join(Embedding, Embedding.chunk_id == Chunk.id)
                        .join(Document, Document.id == Chunk.document_id)
                        .where(
                            Document.assistant_id == assistant_id,
                            Document.status == "ready",
                            Embedding.model == model,
                            Chunk.text.in_(texts),
                        )
                        .limit(512)
                    )
                }
            missing = [text for text in texts if text not in cached]
            for offset in range(0, len(missing), 16):
                with sessions.begin() as lease_db:
                    lease_db.execute(
                        update(Job)
                        .where(Job.document_id == claimed, Job.lease_token == token)
                        .values(lease_until=int(time.time()) + 90)
                    )
                batch = missing[offset : offset + 16]
                vectors = asyncio.run(
                    embed_texts(
                        os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"), model, batch
                    )
                )
                cached.update(zip(batch, vectors, strict=True))
            embeddings = [cached[chunk["text"]] for chunk in chunks]
        except ProviderUnavailable:
            embeddings = []
            embedding_warning = "Lexical index ready; local semantic indexing failed."
    if model and len(chunks) > 64:
        embedding_warning = (
            "Lexical index ready; semantic indexing is limited to 64 chunks per document."
        )
    with sessions.begin() as db:
        # Deleted documents/jobs or superseded leases cannot be resurrected.
        owned = db.execute(
            update(Job)
            .where(Job.document_id == claimed, Job.lease_token == token)
            .values(state="failed" if failure else "succeeded")
            .returning(Job.id)
        ).scalar_one_or_none()
        document = db.get(Document, claimed)
        if owned and document:
            document.status = "failed" if failure else "ready"
            document.error = failure or embedding_warning
            from .website_sync import finish_revision

            finish_revision(db, document)
            from .lexical import index_chunks

            records = [
                Chunk(document_id=claimed, ordinal=i, **chunk) for i, chunk in enumerate(chunks)
            ]
            db.add_all(records)
            db.flush()
            index_chunks(db, records)
            if embeddings:
                db.add_all(
                    Embedding(chunk_id=record.id, model=model, vector=json.dumps(vector))
                    for record, vector in zip(records, embeddings, strict=True)
                )
    return True


def main():
    url = environment_database_url()
    vercel = os.getenv("VERCEL") == "1"
    if vercel:
        from .migrate import migrate

        migrate(url)
    engine, sessions = connect(url)
    try:
        if vercel:
            from .bootstrap import initialize_from_environment

            initialize_from_environment(sessions)
        maintenance_due = 0.0
        idle_seconds = 1
        while True:
            if control_plane_only():
                run_once(sessions)
                time.sleep(60)
                continue
            from .webhooks import deliver_once

            maintenance = time.monotonic() >= maintenance_due
            ingested = run_once(sessions, maintenance=maintenance)
            if maintenance:
                maintenance_due = time.monotonic() + 60
            delivered = deliver_once(sessions)
            from .website_sync import check_once

            checked = check_once(sessions)
            if not ingested and not delivered and not checked:
                from .lexical import backfill_once

                if not backfill_once(sessions):
                    time.sleep(idle_seconds)
                    idle_seconds = min(idle_seconds * 2, 15)
                    continue
            idle_seconds = 1
    except KeyboardInterrupt:
        pass
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
