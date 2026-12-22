"""Project-scoped, operator-approved read-only REST connections."""

import json
import os
from threading import BoundedSemaphore
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select

from .context import database, project_scope, require_writer
from .database import PublicWorkspace
from .remote import RemoteError, fetch
from .runtime_policy import control_plane_only

router = APIRouter(prefix="/v1/projects/{project_id}")
_gate = BoundedSemaphore(2)


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    project_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1, max_length=1000)
    field: str = Field(min_length=1, max_length=80)
    token_env: str = Field(default="", pattern=r"^(REST_TOKEN_[A-Z0-9_]{1,60})?$")

    @field_validator("url")
    @classmethod
    def fixed_https(cls, url):
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.port not in {None, 443}
            or parts.query
            or parts.fragment
            or any(c.isspace() or ord(c) < 32 or c == "\\" for c in url)
        ):
            raise ValueError("Expected a fixed HTTPS URL without credentials, query or fragment")
        return url


def configured_connections():
    raw = os.getenv("REST_CONNECTIONS", "[]") or "[]"
    try:
        if len(raw) > 32000:
            raise ValueError
        entries = json.loads(raw)
        if not isinstance(entries, list) or len(entries) > 20:
            raise ValueError
        catalog = [Connection.model_validate(row) for row in entries]
        if len({(c.project_id, c.id) for c in catalog}) != len(catalog):
            raise ValueError
        return catalog
    except (ValueError, ValidationError):
        raise HTTPException(503, "REST_CONNECTION_CONFIGURATION_INVALID") from None


def project_connections(scope, db):
    require_writer(scope)
    if control_plane_only() or db.scalar(
        select(PublicWorkspace.organization_id).where(
            PublicWorkspace.organization_id == scope[0].organization_id
        )
    ):
        raise HTTPException(403, "USER_RUNTIME_REQUIRED")
    return [c for c in configured_connections() if c.project_id == scope[0].id]


def connection_for(scope, db, connection_id):
    for connection in project_connections(scope, db):
        if connection.id == connection_id:
            return connection
    raise HTTPException(404, "REST_CONNECTION_NOT_FOUND")


def execute(connection):
    token = os.getenv(connection.token_env, "") if connection.token_env else ""
    if connection.token_env and (
        not token or len(token) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in token)
    ):
        raise HTTPException(503, "REST_CONNECTION_CREDENTIAL_UNAVAILABLE")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if not _gate.acquire(blocking=False):
        raise HTTPException(503, "REST_CONNECTION_BUSY")
    try:
        try:
            status, kind, payload, _ = fetch(
                connection.url, headers=headers, allow_redirects=False, max_bytes=65536
            )
            media = kind.split(";", 1)[0].strip().lower()
            if status != 200 or not (media == "application/json" or media.endswith("+json")):
                raise ValueError
            data = json.loads(payload)
            if not isinstance(data, dict):
                raise ValueError
            value = data[connection.field]
            if (
                type(value) not in (str, int, bool)
                or (type(value) is int and abs(value) > 2**53 - 1)
                or (type(value) is str and len(value) > 1000)
                or (token and token in str(value))
            ):
                raise ValueError
            return value
        except (RemoteError, ValueError, KeyError, RecursionError, UnicodeError):
            raise HTTPException(502, "REST_CONNECTION_RESPONSE_INVALID") from None
    finally:
        _gate.release()


@router.get("/rest-connections")
def catalog(scope=Depends(project_scope), db=Depends(database)):
    return {
        "items": [
            {"id": c.id, "name": c.name, "field": c.field, "credential_required": bool(c.token_env)}
            for c in project_connections(scope, db)
        ]
    }


@router.post("/rest-connections/{connection_id}/test")
def test_connection(connection_id: str, scope=Depends(project_scope), db=Depends(database)):
    connection = connection_for(scope, db, connection_id)
    db.commit()  # Release the DB connection before external I/O.
    return {"value": execute(connection)}
