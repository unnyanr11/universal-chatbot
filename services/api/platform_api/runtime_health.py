"""Manager-only, on-demand runtime snapshot; no inference or telemetry storage."""

import os
import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, func, select

from .context import assistant_scope, database
from .database import ArchivedDocument, Document, Job, PublicWorkspace
from .resource_guard import guard

router = APIRouter(prefix="/v1")


@router.get("/assistants/{assistant_id}/runtime-health")
def runtime_health(scope=Depends(assistant_scope), db=Depends(database)):
    assistant, member = scope
    # Shared hosted public tenants must not see the operator's system resources,
    # even if legacy managed mode is deliberately enabled.
    if member.role not in {"owner", "administrator"}:
        raise HTTPException(403, "ROLE_FORBIDDEN")
    if db.get(PublicWorkspace, member.organization_id):
        raise HTTPException(403, "USER_RUNTIME_REQUIRED")

    now = int(time.time())
    state = case(
        (Document.status == "ready", "ready"),
        (Document.status == "failed", "failed"),
        ((Job.state == "running") & (Job.lease_until > now), "processing"),
        (Job.state == "running", "awaiting_retry"),
        (Job.state == "queued", "queued"),
        else_="unknown",
    )
    counts = {
        "ready": 0,
        "failed": 0,
        "processing": 0,
        "queued": 0,
        "awaiting_retry": 0,
        "unknown": 0,
    }
    warnings = 0
    for status, count, with_warning in db.execute(
        select(
            state.label("state"),
            func.count(),
            func.sum(case((Document.error != "", 1), else_=0)),
        )
        .select_from(Document)
        .outerjoin(Job, Job.document_id == Document.id)
        .where(
            Document.assistant_id == assistant.id,
            Document.id.not_in(select(ArchivedDocument.document_id)),
        )
        .group_by(state)
    ):
        counts[status] = count
        if status == "ready":
            warnings = with_warning or 0

    return {
        "checked_at": now,
        "resources": guard.snapshot().report(),
        "guard_enabled": os.getenv("RUNTIME_RESOURCE_GUARD") == "1",
        "indexing": {**counts, "total": sum(counts.values()), "ready_with_warning": warnings},
        "optimizations": {
            "query_embedding_cache": os.getenv("QUERY_EMBED_CACHE") == "1",
            "shared_embeddings": os.getenv("EMBEDDING_DEDUP") == "1",
            "sql_semantic_ranking": db.bind.dialect.name == "postgresql"
            and any(
                os.getenv(key) == "1"
                for key in ("SEMANTIC_SQL_RANK", "SEMANTIC_HNSW", "EMBEDDING_DEDUP")
            ),
            "hnsw_requested": db.bind.dialect.name == "postgresql"
            and os.getenv("SEMANTIC_HNSW") == "1",
            "embedding_model_configured": bool(os.getenv("OLLAMA_EMBED_MODEL")),
        },
    }
