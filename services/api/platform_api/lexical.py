"""Portable inverted index shared by SQLite and PostgreSQL."""

import re
from collections import Counter

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .database import Chunk, ChunkLexical, ChunkTerm, Document
from .runtime_policy import managed_assistants

STOP = set(
    "a an the is are was were do does what when where how which can i you your my of in to for and on it about".split()
)


def tokens(text):
    return [t for t in re.findall(r"\w+", text.lower()) if 1 < len(t) <= 128 and t not in STOP]


def index_chunks(db, chunks):
    if not chunks:
        return
    insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
    metadata, postings = [], []
    for chunk in chunks:
        words = tokens(chunk.text)
        metadata.append({"chunk_id": chunk.id, "length": len(words)})
        postings.extend(
            {"chunk_id": chunk.id, "term": term, "frequency": frequency}
            for term, frequency in Counter(words).items()
        )
    # Ignore races between concurrent backfills; source chunks are immutable.
    db.execute(insert(ChunkLexical).on_conflict_do_nothing(), metadata)
    if postings:
        db.execute(insert(ChunkTerm).on_conflict_do_nothing(), postings)


def backfill_once(sessions):
    from .runtime_policy import control_plane_only

    if control_plane_only():
        return False
    with sessions.begin() as db:
        chunks = list(
            db.scalars(
                select(Chunk)
                .join(Document)
                .outerjoin(ChunkLexical, ChunkLexical.chunk_id == Chunk.id)
                .where(
                    Document.status == "ready",
                    Document.assistant_id.in_(managed_assistants()),
                    ChunkLexical.chunk_id.is_(None),
                )
                .order_by(Chunk.id)
                .limit(32)
                .with_for_update(of=Chunk, skip_locked=True)
            )
        )
        index_chunks(db, chunks)
        return bool(chunks)
