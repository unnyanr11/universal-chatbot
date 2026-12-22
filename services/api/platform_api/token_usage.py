"""Constant-size usage and owner-entered rate estimates in the executing runtime."""

import hashlib
import json
import logging
from contextlib import contextmanager
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import BigInteger, case, cast, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from .context import assistant_scope, database
from .database import AssistantBackupProvider, AssistantTokenUsage
from .inference import ProviderUnavailable
from .token_report import Capture, current
from .usage import reserve, utc_day

router = APIRouter(prefix="/v1")
logger = logging.getLogger(__name__)
SLOTS = ("primary", "backup")
COUNTERS = ("input_tokens", "output_tokens", "reported", "unknown", "priced", "cost_nanos")


def model_identity(provider):
    if provider is None or not getattr(provider, "model", ""):
        return "", "", ""
    name, model = getattr(provider, "name", "ollama"), provider.model
    key = hashlib.sha256(
        json.dumps([name, model, getattr(provider, "base_url", "")]).encode()
    ).hexdigest()
    return name, model, key


def insert_row(db, assistant_id, slot, day, **values):
    insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    return insert(AssistantTokenUsage).values(
        assistant_id=assistant_id, slot=slot, day=day, **values
    )


def record(sessions, assistant_id, slot, rate_key, counts, day):
    """One atomic aggregate mutation; prices are applied only to matching models."""
    row = AssistantTokenUsage
    incoming, outgoing = counts if counts is not None else (0, 0)
    report = int(counts is not None)
    increments = {
        "input_tokens": incoming,
        "output_tokens": outgoing,
        "reported": report,
        "unknown": 1 - report,
        "priced": 0,
        "cost_nanos": 0,
    }
    # Rates in thousandths of USD per million tokens equal nano-USD per token.
    eligible = (
        (row.rate_key == rate_key)
        & (row.rate_key != "")
        & row.input_rate.is_not(None)
        & row.output_rate.is_not(None)
        & (report == 1)
    )
    applied = increments | {
        "priced": case((eligible, 1), else_=0),
        "cost_nanos": case(
            (
                eligible,
                cast(row.input_rate, BigInteger) * incoming
                + cast(row.output_rate, BigInteger) * outgoing,
            ),
            else_=0,
        ),
    }
    fields = {
        f"{prefix}_{key}": value
        for prefix in ("today", "total")
        for key, value in increments.items()
    }
    updates = {"day": case((row.day >= day, row.day), else_=day)}
    for key, value in applied.items():
        today = getattr(row, "today_" + key)
        # Late completions from previous UTC days still increment lifetime only.
        updates["today_" + key] = case(
            (row.day > day, today), (row.day == day, today + value), else_=value
        )
        updates["total_" + key] = getattr(row, "total_" + key) + value
    with sessions.begin() as db:
        statement = insert_row(db, assistant_id, slot, day, **fields)
        db.execute(
            statement.on_conflict_do_update(
                index_elements=[row.assistant_id, row.slot], set_=updates
            )
        )


@contextmanager
def measured_attempt(sessions, assistant_id, provider, slot="primary"):
    """Admission first, then isolated capture. Telemetry failures cannot retry a billed call."""
    day = reserve(sessions, assistant_id)
    _, _, key = model_identity(provider)
    capture = Capture()
    token = current.set(capture)
    try:
        yield
    finally:
        try:
            current.reset(token)
        except ValueError:
            # A disconnected async generator can be finalized in another task.
            # Its original context is gone; still record the admitted attempt.
            pass
        try:
            record(sessions, assistant_id, slot, key, capture.counts, day)
        except SQLAlchemyError:
            logger.warning("AI token telemetry could not be saved")


def connection(request, db, assistant_id, slot):
    from .providers import provider_from_row, resolve_provider

    try:
        if slot == "primary":
            return resolve_provider(request, db, assistant_id)
        row = db.get(AssistantBackupProvider, assistant_id)
        return provider_from_row(request, row) if row else None
    except ProviderUnavailable:
        return None


def usd(nanos):
    return format(Decimal(nanos) / Decimal(1_000_000_000), "f")


def snapshot(request, db, assistant_id, slot):
    row = db.get(AssistantTokenUsage, (assistant_id, slot))
    name, model, key = model_identity(connection(request, db, assistant_id, slot))
    matched = bool(row and key and key == row.rate_key)
    result = {
        "slot": slot,
        "provider": name,
        "model": model,
        "rate_key": key,
        "revision": row.revision if row else 0,
        "input_rate": str(Decimal(row.input_rate) / 1000)
        if matched and row.input_rate is not None
        else None,
        "output_rate": str(Decimal(row.output_rate) / 1000)
        if matched and row.output_rate is not None
        else None,
    }
    for prefix in ("today", "total"):
        values = {
            name: getattr(row, f"{prefix}_{name}")
            if row and (prefix == "total" or row.day == utc_day())
            else 0
            for name in COUNTERS
        }
        values["estimated_usd"] = usd(values.pop("cost_nanos")) if values["priced"] else None
        result[prefix] = values
    return result


class Rates(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0, strict=True)
    rate_key: str = Field(pattern=r"^[a-f0-9]{64}$")
    input_rate: Decimal | None = Field(ge=0, le=1000, decimal_places=3)
    output_rate: Decimal | None = Field(ge=0, le=1000, decimal_places=3)

    @model_validator(mode="after")
    def paired(self):
        if (self.input_rate is None) != (self.output_rate is None):
            raise ValueError("Set both rates or clear both")
        return self


@router.get("/assistants/{assistant_id}/token-usage")
def get_usage(request: Request, scope=Depends(assistant_scope), db=Depends(database)):
    if scope[1].role not in {"owner", "administrator", "developer", "analyst"}:
        raise HTTPException(403, "ROLE_FORBIDDEN")
    return {
        "can_manage": scope[1].role in {"owner", "administrator"},
        "items": [snapshot(request, db, scope[0].id, slot) for slot in SLOTS],
    }


@router.put("/assistants/{assistant_id}/token-usage/{slot}")
def rates(
    slot: Literal["primary", "backup"],
    body: Rates,
    request: Request,
    scope=Depends(assistant_scope),
    db=Depends(database),
):
    if scope[1].role not in {"owner", "administrator"}:
        raise HTTPException(403, "ROLE_FORBIDDEN")
    assistant_id = scope[0].id
    _, _, key = model_identity(connection(request, db, assistant_id, slot))
    if not key or key != body.rate_key:
        raise HTTPException(409, "AI_RATE_MODEL_CHANGED")
    row = AssistantTokenUsage
    values = {
        "rate_key": key,
        "input_rate": int(body.input_rate * 1000) if body.input_rate is not None else None,
        "output_rate": int(body.output_rate * 1000) if body.output_rate is not None else None,
        "revision": body.revision + 1,
    }
    if body.revision == 0:
        statement = insert_row(db, assistant_id, slot, utc_day(), **values)
        changed = db.scalar(
            statement.on_conflict_do_update(
                index_elements=[row.assistant_id, row.slot], set_=values, where=row.revision == 0
            ).returning(row.assistant_id)
        )
    else:
        changed = db.scalar(
            update(row)
            .where(
                row.assistant_id == assistant_id, row.slot == slot, row.revision == body.revision
            )
            .values(**values)
            .returning(row.assistant_id)
        )
    if changed is None:
        raise HTTPException(409, "USAGE_REVISION_CHANGED")
    from .management import audit

    audit(db, scope[0].project_id, scope[1].user_id, "ai_rates_configured", assistant_id)
    db.commit()
    db.expire_all()
    return snapshot(request, db, assistant_id, slot)
