"""Bounded tenant-scoped vector retrieval with optional SQL ranking."""

import asyncio
import heapq
import json
import math
import os
import re

from fastapi import HTTPException
from sqlalchemy import Float, cast, func, literal, select, true
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from .database import Chunk, Document, Embedding, EmbeddingPayload
from .embedding_storage import payload_join, resolved_vector
from .inference import ProviderUnavailable, embed_texts
from .resource_guard import guard
from .retrieval_scope import visible_documents
from .vector_index import hnsw_rank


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


def candidates(db, assistant_id, model, *, preview=False):
    return (
        visible_documents(
            db,
            select(
                Embedding.chunk_id,
                resolved_vector(),
                Chunk.document_id.label("source_id"),
                Chunk.ordinal,
            )
            .join(Chunk, Embedding.chunk_id == Chunk.id)
            .join(Document, Chunk.document_id == Document.id)
            .outerjoin(EmbeddingPayload, payload_join())
            .where(Embedding.model == model),
            assistant_id,
            preview=preview,
        )
        .order_by(Chunk.document_id, Chunk.ordinal, Chunk.id)
        .limit(5000)
    )


def python_rank(db, statement, vector):
    rows = db.execute(
        statement.with_only_columns(
            Embedding.chunk_id, resolved_vector(), maintain_column_froms=True
        )
    ).all()
    if not rows:
        raise HTTPException(409, "SEMANTIC_INDEX_NOT_READY")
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

    return heapq.nlargest(20, scores(), key=lambda p: p["score"])


def postgres_rank(db, statement, vector):
    """Exact cosine over the same bounded corpus, without exporting vectors."""
    corpus = statement.cte("semantic_corpus").prefix_with("MATERIALIZED", dialect="postgresql")
    encoded = cast(corpus.c.vector, JSONB)
    parts = (
        func.jsonb_array_elements(encoded)
        .table_valued("value", with_ordinality="position")
        .render_derived()
        .lateral()
    )
    query_parts = (
        func.unnest(literal(vector, type_=ARRAY(Float)))
        .table_valued("value", with_ordinality="position")
        .render_derived()
    )
    component = cast(parts.c.value, Float)
    query_component = query_parts.c.value
    norm = math.sqrt(sum(x * x for x in vector))
    score = (
        func.sum(component * query_component)
        / func.nullif(norm * func.sqrt(func.sum(component * component)), 0.0)
    ).label("score")
    ranked = (
        select(corpus.c.chunk_id, corpus.c.source_id, corpus.c.ordinal, score)
        .select_from(corpus)
        .join(parts, true())
        .join(query_parts, parts.c.position == query_parts.c.position)
        .where(func.jsonb_array_length(encoded) == len(vector))
        .group_by(corpus.c.chunk_id, corpus.c.source_id, corpus.c.ordinal)
        .cte("semantic_scores")
    )
    best = [
        {"chunk_id": row.chunk_id, "score": float(row.score)}
        for row in db.execute(
            select(ranked.c.chunk_id, ranked.c.score)
            .where(ranked.c.score > 0)
            .order_by(
                ranked.c.score.desc(), ranked.c.source_id, ranked.c.ordinal, ranked.c.chunk_id
            )
            .limit(20)
        )
    ]
    if not best and db.scalar(select(corpus.c.chunk_id).limit(1)) is None:
        raise HTTPException(409, "SEMANTIC_INDEX_NOT_READY")
    return best


async def semantic_retrieve(
    db, assistant_id, query, method, lexical, *, preview=False, cache=None, gate=None
):
    if guard.busy():
        raise HTTPException(503, "LOCAL_EMBEDDINGS_UNAVAILABLE")
    model = os.getenv("OLLAMA_EMBED_MODEL", "")
    base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    key = cache.key(assistant_id, base_url, model, query) if cache and model else None
    vector = cache.get(key) if key is not None else None
    if vector is None:
        acquired = False
        try:
            if gate is not None:
                await asyncio.wait_for(gate.acquire(), timeout=0.1)
                acquired = True
            async with asyncio.timeout(65):
                vector = (await embed_texts(base_url, model, [query]))[0]
        except (ProviderUnavailable, TimeoutError):
            raise HTTPException(503, "LOCAL_EMBEDDINGS_UNAVAILABLE") from None
        finally:
            if acquired:
                gate.release()
        if key is not None:
            cache.remember(key, vector)
    statement = candidates(db, assistant_id, model, preview=preview)
    postgres = db.bind.dialect.name == "postgresql"
    ann = postgres and os.getenv("SEMANTIC_HNSW") == "1"
    best = hnsw_rank(db, assistant_id, model, vector, preview=preview) if ann else None
    if best is None:
        if postgres and (
            ann or os.getenv("SEMANTIC_SQL_RANK") == "1" or os.getenv("EMBEDDING_DEDUP") == "1"
        ):
            best = postgres_rank(db, statement, vector)
        else:
            best = python_rank(db, statement, vector)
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
