"""Portable inverted index shared by SQLite and PostgreSQL."""

import re
import unicodedata
from collections import Counter

from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .database import Chunk, ChunkLexical, ChunkTerm, Document
from .runtime_policy import managed_assistants

STOP = set(
    "a an the is are was were do does what when where how which can i you your my of in to for and on it about".split()
)


TOKENIZER_VERSION = 2
ASCII_WORDS = re.compile(r"\w+")


def is_cjk(char):
    value = ord(char)
    return 0x3400 <= value <= 0x9FFF or 0x20000 <= value <= 0x323AF or 0x3040 <= value <= 0x30FF


def tokens(text):
    """Keep combining marks within words and segment Han/kana into bigrams."""
    if text.isascii():
        return [
            word
            for word in ASCII_WORDS.findall(text.lower())
            if 1 < len(word) <= 128 and word not in STOP
        ]
    result, run = [], []
    cjk = False

    def flush():
        if not run:
            return
        word = "".join(run)
        if cjk:
            result.extend(word[i : i + 2] for i in range(max(1, len(word) - 1)))
        elif 1 < len(word) <= 128 and word not in STOP:
            result.append(word)
        run.clear()

    for char in unicodedata.normalize("NFKC", text).casefold():
        kind = unicodedata.category(char)
        if kind.startswith("M") and run:
            run.append(char)
        elif char.isalnum() or char == "_":
            next_cjk = is_cjk(char)
            if run and next_cjk != cjk:
                flush()
            cjk = next_cjk
            run.append(char)
        else:
            flush()
    flush()
    return result


def index_chunks(db, chunks, *, replace_stale=False):
    if not chunks:
        return
    insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
    metadata, postings = [], []
    if replace_stale:
        ids = [chunk.id for chunk in chunks]
        # Only stale entries are replaced. The worker holds chunk row locks on
        # PostgreSQL; the metadata and postings change in one transaction.
        stale = list(
            db.scalars(
                select(ChunkLexical.chunk_id).where(
                    ChunkLexical.chunk_id.in_(ids),
                    ChunkLexical.tokenizer_version != TOKENIZER_VERSION,
                )
            )
        )
        if stale:
            db.execute(delete(ChunkTerm).where(ChunkTerm.chunk_id.in_(stale)))
            db.execute(delete(ChunkLexical).where(ChunkLexical.chunk_id.in_(stale)))
    for chunk in chunks:
        words = tokens(chunk.text)
        metadata.append(
            {"chunk_id": chunk.id, "length": len(words), "tokenizer_version": TOKENIZER_VERSION}
        )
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
                    or_(
                        ChunkLexical.chunk_id.is_(None),
                        ChunkLexical.tokenizer_version != TOKENIZER_VERSION,
                    ),
                )
                .order_by(Chunk.id)
                .limit(32)
                .with_for_update(of=Chunk, skip_locked=True)
            )
        )
        index_chunks(db, chunks, replace_stale=True)
        return bool(chunks)
