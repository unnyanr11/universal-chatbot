"""Optional per-assistant deduplicated vectors with independent citation ownership."""

import hashlib
import json

from sqlalchemy import String, and_, column, delete, exists, func, literal, select, values
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .database import Assistant, Chunk, Document, Embedding, EmbeddingPayload


def payload_identity(assistant_id, model, text):
    return hashlib.sha256(
        json.dumps([assistant_id, model, text], ensure_ascii=False).encode()
    ).hexdigest()


def payload_join():
    return and_(
        Embedding.payload_id == EmbeddingPayload.id,
        EmbeddingPayload.assistant_id == Document.assistant_id,
        EmbeddingPayload.model == Embedding.model,
    )


def resolved_vector():
    return func.coalesce(EmbeddingPayload.vector, Embedding.vector).label("vector")


def lock_assistant(db, assistant_id):
    # Serialize changes to shared payload ownership, but never hold this
    # lock over extraction or calls to the embedding provider.
    return db.scalar(select(Assistant.id).where(Assistant.id == assistant_id).with_for_update())


def reclaim_payloads(db, assistant_id, ids):
    if ids:
        db.execute(
            delete(EmbeddingPayload).where(
                EmbeddingPayload.assistant_id == assistant_id,
                EmbeddingPayload.id.in_(ids),
                ~exists(select(Embedding.id).where(Embedding.payload_id == EmbeddingPayload.id)),
            )
        )


def store_shared(db, assistant_id, model, records, cached, generated):
    """Caller holds the assistant lock. Return False if a cached source vanished."""
    keys = {record.text: payload_identity(assistant_id, model, record.text) for record in records}
    insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    existing = set(
        db.scalars(
            select(EmbeddingPayload.id).where(
                EmbeddingPayload.assistant_id == assistant_id,
                EmbeddingPayload.model == model,
                EmbeddingPayload.id.in_(keys.values()),
            )
        )
    )
    # Only existing payload IDs matched to ready cached passages are reusable.
    ready = {key for text, key in keys.items() if text in cached and key in existing}
    copies = [(keys[text], source) for text, source in cached.items() if keys[text] not in existing]
    row = EmbeddingPayload
    if copies:
        mapping = (
            values(column("id", String), column("source", String), name="shared_copies")
            .data(copies)
            .cte()
        )
        ready.update(
            db.scalars(
                insert(row)
                .from_select(
                    ["id", "assistant_id", "model", "vector"],
                    select(mapping.c.id, literal(assistant_id), literal(model), resolved_vector())
                    .join(Embedding, Embedding.chunk_id == mapping.c.source)
                    .join(Chunk, Chunk.id == Embedding.chunk_id)
                    .join(Document, Document.id == Chunk.document_id)
                    .outerjoin(row, payload_join())
                    .where(
                        Document.assistant_id == assistant_id,
                        Document.status == "ready",
                        Embedding.model == model,
                    ),
                )
                .on_conflict_do_nothing(index_elements=[row.id])
                .returning(row.id)
            )
        )
    fresh = [
        {
            "id": keys[text],
            "assistant_id": assistant_id,
            "model": model,
            "vector": json.dumps(vector),
        }
        for text, vector in generated.items()
        if keys[text] not in existing
    ]
    if fresh:
        ready.update(
            db.scalars(
                insert(row)
                .values(fresh)
                .on_conflict_do_nothing(index_elements=[row.id])
                .returning(row.id)
            )
        )
    ready.update(keys[text] for text in generated if keys[text] in existing)
    if ready != set(keys.values()):
        reclaim_payloads(db, assistant_id, ready)
        return False
    db.add_all(
        Embedding(chunk_id=record.id, model=model, payload_id=keys[record.text], vector="[]")
        for record in records
    )
    return True
