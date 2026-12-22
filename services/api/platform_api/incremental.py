"""Reuse exact, immutable passage artifacts without exporting stored vectors or postings."""

from sqlalchemy import Integer, String, column, func, insert, literal, select, values

from .database import (
    Chunk,
    ChunkLexical,
    ChunkTerm,
    Document,
    Embedding,
    EmbeddingPayload,
    identifier,
)
from .embedding_storage import payload_join, resolved_vector
from .lexical import TOKENIZER_VERSION, index_chunks

BATCH = 64


def table(name, columns, rows):
    return values(*(column(key, kind) for key, kind in columns), name=name).data(rows).cte()


def reusable_chunks(db, assistant_id, texts, *, model=None):
    """One deterministic source ID per exact text; never transfer vectors or postings."""
    texts = list(dict.fromkeys(texts))
    cached = {}
    for offset in range(0, len(texts), BATCH):
        batch = texts[offset : offset + BATCH]
        requested = table(
            "requested_passages",
            [("position", Integer), ("content", String)],
            list(enumerate(batch)),
        )
        query = (
            select(requested.c.position, func.min(Chunk.id).label("source_id"))
            .select_from(requested)
            .join(Chunk, Chunk.text == requested.c.content)
            .join(Document, Document.id == Chunk.document_id)
            .where(Document.assistant_id == assistant_id, Document.status == "ready")
        )
        if model is None:
            query = query.join(ChunkLexical, ChunkLexical.chunk_id == Chunk.id).where(
                ChunkLexical.tokenizer_version == TOKENIZER_VERSION
            )
        else:
            query = query.join(Embedding, Embedding.chunk_id == Chunk.id).where(
                Embedding.model == model
            )
        cached.update(
            (batch[row.position], row.source_id)
            for row in db.execute(query.group_by(requested.c.position))
        )
    return cached


def pairs_table(rows):
    return table(
        "reuse_pairs",
        [("destination", String), ("source", String)],
        rows,
    )


def copy_lexical(db, assistant_id, records):
    """Copy current-version metadata/postings in SQL, tokenize only unmatched passages."""
    if not records:
        return
    cached = reusable_chunks(db, assistant_id, [chunk.text for chunk in records])
    for offset in range(0, len(records), BATCH):
        batch = records[offset : offset + BATCH]
        pairs = [(chunk.id, cached[chunk.text]) for chunk in batch if chunk.text in cached]
        copied = set()
        if pairs:
            source_ids = sorted({source for _, source in pairs})
            # Backfill locks source chunks before replacing postings; deletion
            # cascades from the chunk. Hold shared locks until both copies finish.
            locked = set(
                db.scalars(
                    select(Chunk.id)
                    .join(Document, Document.id == Chunk.document_id)
                    .where(
                        Chunk.id.in_(source_ids),
                        Document.assistant_id == assistant_id,
                        Document.status == "ready",
                    )
                    .order_by(Chunk.id)
                    .with_for_update(read=True, of=Chunk)
                )
            )
            pairs = [(destination, source) for destination, source in pairs if source in locked]
        if pairs:
            mapping = pairs_table(pairs)
            copied = set(
                db.scalars(
                    insert(ChunkLexical)
                    .from_select(
                        ["chunk_id", "length", "tokenizer_version"],
                        select(
                            mapping.c.destination,
                            ChunkLexical.length,
                            ChunkLexical.tokenizer_version,
                        )
                        .join(ChunkLexical, ChunkLexical.chunk_id == mapping.c.source)
                        .where(ChunkLexical.tokenizer_version == TOKENIZER_VERSION),
                    )
                    .returning(ChunkLexical.chunk_id)
                )
            )
            valid = (
                pairs_table(
                    [
                        (destination, source)
                        for destination, source in pairs
                        if destination in copied
                    ]
                )
                if copied
                else None
            )
            if valid is not None:
                db.execute(
                    insert(ChunkTerm).from_select(
                        ["chunk_id", "term", "frequency"],
                        select(valid.c.destination, ChunkTerm.term, ChunkTerm.frequency).join(
                            ChunkTerm, ChunkTerm.chunk_id == valid.c.source
                        ),
                    )
                )
        index_chunks(db, [chunk for chunk in batch if chunk.id not in copied])


def copy_embeddings(db, assistant_id, model, records, cached):
    """Copy vector bytes inside the DB; each destination gets its own independent row."""
    pairs = [
        (identifier(), chunk.id, cached[chunk.text]) for chunk in records if chunk.text in cached
    ]
    if not pairs:
        return 0
    mapping = table(
        "embedding_copies",
        [("id", String), ("destination", String), ("source", String)],
        pairs,
    )
    return len(
        db.scalars(
            insert(Embedding)
            .from_select(
                ["id", "chunk_id", "model", "vector"],
                select(mapping.c.id, mapping.c.destination, literal(model), resolved_vector())
                .join(Embedding, Embedding.chunk_id == mapping.c.source)
                .join(Chunk, Chunk.id == Embedding.chunk_id)
                .join(Document, Document.id == Chunk.document_id)
                .outerjoin(EmbeddingPayload, payload_join())
                .where(
                    Document.assistant_id == assistant_id,
                    Document.status == "ready",
                    Embedding.model == model,
                ),
            )
            .returning(Embedding.chunk_id)
        ).all()
    )
