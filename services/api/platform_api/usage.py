"""Constant-size, per-assistant admission counters in the executing runtime."""

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .context import assistant_scope, database
from .database import AssistantUsage
from .inference import ProviderUnavailable

router = APIRouter(prefix="/v1")
DEFAULT_LIMIT = 1000


def utc_day():
    return int(time.time()) // 86400


def insert_for(db, assistant_id, day, **overrides):
    insert = postgres_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    values = dict(daily_limit=DEFAULT_LIMIT, day=day, attempts=0, total_attempts=0, revision=0)
    return insert(AssistantUsage).values(assistant_id=assistant_id, **(values | overrides))


def reserve(sessions, assistant_id):
    """Commit one attempt before calling any generation provider.

    Failed or interrupted calls still consume a slot because the provider may
    already have accepted/billed the request. No network wait holds a DB lock.
    """
    day = utc_day()
    with sessions.begin() as db:
        row = AssistantUsage
        current = case((row.day >= day, row.attempts), else_=0)
        statement = insert_for(db, assistant_id, day, attempts=1, total_attempts=1)
        admitted = db.scalar(
            statement.on_conflict_do_update(
                index_elements=[row.assistant_id],
                set_={
                    "day": case((row.day >= day, row.day), else_=day),
                    "attempts": current + 1,
                    "total_attempts": row.total_attempts + 1,
                },
                where=current < row.daily_limit,
            ).returning(row.assistant_id)
        )
        if admitted is None:
            raise ProviderUnavailable(code="AI_DAILY_LIMIT_REACHED")
    return day


def snapshot(db, assistant_id, can_manage):
    row = db.get(AssistantUsage, assistant_id)
    day = utc_day()
    limit = row.daily_limit if row else DEFAULT_LIMIT
    used = row.attempts if row and row.day == day else 0
    return {
        "daily_limit": limit,
        "attempts_today": used,
        "remaining_today": max(0, limit - used),
        "total_attempts": row.total_attempts if row else 0,
        "reset_at": (day + 1) * 86400,
        "revision": row.revision if row else 0,
        "can_manage": can_manage,
    }


class UsageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    daily_limit: int = Field(ge=0, le=100000, strict=True)
    revision: int = Field(ge=0, strict=True)


@router.get("/assistants/{assistant_id}/usage")
def usage(scope=Depends(assistant_scope), db=Depends(database)):
    if scope[1].role not in {"owner", "administrator", "developer", "analyst"}:
        raise HTTPException(403, "ROLE_FORBIDDEN")
    return snapshot(db, scope[0].id, scope[1].role in {"owner", "administrator"})


@router.put("/assistants/{assistant_id}/usage")
def configure(body: UsageInput, scope=Depends(assistant_scope), db=Depends(database)):
    if scope[1].role not in {"owner", "administrator"}:
        raise HTTPException(403, "ROLE_FORBIDDEN")
    assistant_id = scope[0].id
    row = AssistantUsage
    statement = insert_for(
        db, assistant_id, utc_day(), daily_limit=body.daily_limit, revision=body.revision + 1
    )
    # A new policy starts at revision zero; attempts do not change its revision.
    if body.revision == 0:
        changed = db.scalar(
            statement.on_conflict_do_update(
                index_elements=[row.assistant_id],
                set_={"daily_limit": body.daily_limit, "revision": 1},
                where=row.revision == 0,
            ).returning(row.assistant_id)
        )
    else:
        changed = db.scalar(
            update(row)
            .where(row.assistant_id == assistant_id, row.revision == body.revision)
            .values(daily_limit=body.daily_limit, revision=body.revision + 1)
            .returning(row.assistant_id)
        )
    if changed is None:
        raise HTTPException(409, "USAGE_REVISION_CHANGED")
    from .management import audit

    audit(db, scope[0].project_id, scope[1].user_id, "ai_budget_configured", assistant_id)
    db.commit()
    db.expire_all()
    return snapshot(db, assistant_id, True)
