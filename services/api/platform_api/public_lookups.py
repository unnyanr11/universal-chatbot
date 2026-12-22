"""Opt-in native public reads: local cache, durable cost cap, no provider I/O under DB locks."""

import hashlib
import os
import time
from collections import OrderedDict
from threading import Lock

from anyio import to_thread
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from . import rest_connections
from .database import IntegrationCounter, Project, PublicWorkspace
from .runtime_policy import control_plane_only

_cache = OrderedDict()
_inflight = set()
_lock = Lock()
CACHE_LIMIT = 64


def approved(db, project_id):
    if control_plane_only():
        return {}
    try:
        connections = {
            c.id: c
            for c in rest_connections.configured_connections()
            if isinstance(c, rest_connections.NativeConnection)
            and c.project_id == project_id
            and c.public_read is not None
        }
    except HTTPException:
        # Invalid operator configuration must not break ordinary workflows.
        return {}
    if not connections:
        return {}
    organization_id = db.scalar(select(Project.organization_id).where(Project.id == project_id))
    if not organization_id or db.get(PublicWorkspace, organization_id) is not None:
        return {}
    return connections


def fingerprint(connection):
    # The credential value itself is never retained in the cache key. Rotating
    # it or changing any approved configuration invalidates cached values.
    data = connection.model_dump_json()
    secret = os.getenv(getattr(connection, "credential_env", ""), "")
    return hashlib.sha256((data + "\0" + secret).encode()).digest()


def reserve(db, connection):
    day = int(time.time()) // 86400
    key = (
        "public-read:"
        + hashlib.sha256((connection.project_id + "\0" + connection.id).encode()).hexdigest()
        + f":{day}"
    )
    insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
    used = db.execute(
        insert(IntegrationCounter)
        .values(key=key, total=1)
        .on_conflict_do_update(
            index_elements=[IntegrationCounter.key],
            set_={"total": IntegrationCounter.total + 1},
            where=IntegrationCounter.total < connection.public_read.daily_limit,
        )
        .returning(IntegrationCounter.total)
    ).scalar_one_or_none()
    if used is None:
        raise HTTPException(429, "PUBLIC_LOOKUP_LIMIT_REACHED")


async def read(db, connection):
    key = (db.bind, fingerprint(connection))
    now = time.monotonic()
    with _lock:
        entry = _cache.get(key)
        if entry and entry[1] > now:
            _cache.move_to_end(key)
            return entry[0], False
        _cache.pop(key, None)
        if key in _inflight:
            raise HTTPException(503, "PUBLIC_LOOKUP_BUSY")
        # Bound in-flight keys as well as cache entries.
        if len(_inflight) >= 2:
            raise HTTPException(503, "PUBLIC_LOOKUP_BUSY")
        _inflight.add(key)
    try:
        reserve(db, connection)
        db.commit()
        # Provider I/O is synchronous and bounded; move it off the event loop
        # after the reservation commits and releases all DB locks.
        try:
            value = await to_thread.run_sync(rest_connections.execute, connection)
            if type(value) not in (int, bool) or (type(value) is int and abs(value) > 2**53 - 1):
                raise HTTPException(502, "PUBLIC_LOOKUP_UNSAFE_RESULT")
        except HTTPException:
            value = None
        # Failures aren't cached, but their attempt remains charged.
        if value is not None:
            with _lock:
                _cache[key] = (value, time.monotonic() + connection.public_read.cache_seconds)
                _cache.move_to_end(key)
                while len(_cache) > CACHE_LIMIT:
                    _cache.popitem(last=False)
        return value, True
    finally:
        with _lock:
            _inflight.discard(key)
