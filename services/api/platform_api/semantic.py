"""Small tenant-filtered vector index in the relational DB; no new database dependency."""

import heapq
import json
import math
import os
import re

from fastapi import HTTPException
from sqlalchemy import select

from .database import Chunk, Document, Embedding
from .inference import ProviderUnavailable, embed_texts
from .retrieval_scope import visible_documents


def diverse_passages(ranked, limit=4):
    """Suppress duplicate and strongly overlapping chunks, preserving ranking order."""
    result, seen = [], []
    for passage in ranked:
        words = set(re.findall(r"\w+", passage["text"].casefold()))
        if not words or any(len(words & prior) / len(words | prior) >= 0.85 for prior in seen):
            continue
        result.append(passage)
        seen.append(words)
        if len(result) == limit:
            break
    return result


async def semantic_retrieve(db, assistant_id, query, method, lexical, *, preview=False):
    model = os.getenv("OLLAMA_EMBED_MODEL", "")
    base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    try:
        vector = (await embed_texts(base_url, model, [query]))[0]
    except ProviderUnavailable:
        raise HTTPException(503, "LOCAL_EMBEDDINGS_UNAVAILABLE") from None
    rows = db.execute(
        visible_documents(
            db,
            select(Embedding.chunk_id, Embedding.vector)
            .join(Chunk, Embedding.chunk_id == Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            .where(Embedding.model == model),
            assistant_id,
            preview=preview,
        )
        .order_by(Chunk.document_id, Chunk.ordinal, Chunk.id)
        .limit(5000)
    ).all()
    if not rows:
        raise HTTPException(409, "SEMANTIC_INDEX_NOT_READY")
    # The vector scan needs neither the source file BLOB nor passage text.
    # Fetch only vectors; hydrate the best candidates after ranking.
    norm = math.sqrt(sum(x * x for x in vector))

    def scores():
        for chunk_id, encoded in rows:
            other = json.loads(encoded)
            if len(other) != len(vector):
                continue
            denominator = norm * math.sqrt(sum(x * x for x in other))
            cosine = (
                sum(a * b for a, b in zip(vector, other, strict=True)) / denominator
                if denominator
                else 0
            )
            if cosine > 0:
                yield {"chunk_id": chunk_id, "score": cosine}

    best = heapq.nlargest(20, scores(), key=lambda p: p["score"])
    records = (
        {
            row.chunk_id: row._asdict()
            for row in db.execute(
                visible_documents(
                    db,
                    select(
                        Chunk.id.label("chunk_id"),
                        Chunk.document_id,
                        Document.title,
                        Chunk.page,
                        Chunk.text,
                    )
                    .join(Document)
                    .where(Chunk.id.in_([p["chunk_id"] for p in best])),
                    assistant_id,
                    preview=preview,
                )
            )
        }
        if best
        else {}
    )
    scored = [{**p, **records[p["chunk_id"]]} for p in best if p["chunk_id"] in records]
    if method == "semantic":
        return diverse_passages(scored[:20])
    # Reciprocal rank fusion uses ranks rather than mixing incompatible score scales.
    fused = {}
    for ranking in (scored[:20], lexical):
        for rank, passage in enumerate(ranking, 1):
            current = fused.setdefault(passage["chunk_id"], {**passage, "score": 0})
            current["score"] += 1 / (60 + rank)
    return diverse_passages(sorted(fused.values(), key=lambda p: p["score"], reverse=True))
