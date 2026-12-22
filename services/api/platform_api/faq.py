"""Bounded exact FAQ lookup before lexical, semantic or model inference."""

import re

from sqlalchemy import func, select

from .database import Chunk, Document
from .retrieval_scope import visible_documents

MAX_FAQ_SOURCES = 500


def normalize_question(value):
    # Preserve significant punctuation (C++ is not C, 1.5 is not 15).
    return " ".join(value.casefold().split()).rstrip("?.!").rstrip()


def exact_faq(db, assistant_id, question, *, preview=False):
    key = normalize_question(question)
    if not key or len(question) > 300:
        return None
    # First chunks only. The bounded scan avoids sending a question to an
    # embedding model. If the scope exceeds the cap, never pick a partial match.
    statement = visible_documents(
        db,
        select(Chunk.id, Chunk.document_id, Chunk.page, Chunk.text, Document.title)
        .join(Document)
        .where(Chunk.ordinal == 0, Document.title.like("FAQ - %")),
        assistant_id,
        preview=preview,
    ).limit(MAX_FAQ_SOURCES + 1)
    rows = db.execute(statement).all()
    if len(rows) > MAX_FAQ_SOURCES:
        return None
    matches = []
    for row in rows:
        match = re.fullmatch(r"Question: ([^\n]+)\nAnswer: (.+)", row.text, re.S)
        if match and normalize_question(match[1]) == key:
            matches.append((row._asdict(), match[2].strip()))
    if not matches:
        return None
    evidence = [
        {"chunk_id": row["id"], **{k: row[k] for k in ("document_id", "page", "text", "title")}}
        for row, _ in matches[:4]
    ]
    # Multiple approved sources with the same question may disagree. Avoid
    # guessing which should win, even if a conflicting entry ranks poorly.
    if len(matches) > 1:
        return (
            "More than one approved FAQ matches this question. Please contact the assistant owner to clarify the answer.",
            evidence,
            "faq_conflict",
        )
    if (
        db.scalar(
            select(func.count())
            .select_from(Chunk)
            .where(Chunk.document_id == evidence[0]["document_id"])
        )
        != 1
    ):
        return None
    return "[1] " + matches[0][1], evidence, "faq"
