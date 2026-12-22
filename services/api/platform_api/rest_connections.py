"""Project-scoped, operator-approved read-only REST connections."""

import json
import os
import re
from threading import BoundedSemaphore
from typing import Literal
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


class ConnectionBase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    project_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)


class Connection(ConnectionBase):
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


class PublicRead(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    daily_limit: int = Field(ge=1, le=500)
    cache_seconds: int = Field(ge=15, le=300)


class NativeConnection(ConnectionBase):
    public_read: PublicRead | None = None


class SheetsConnection(NativeConnection):
    kind: Literal["google_sheets"]
    spreadsheet_id: str = Field(pattern=r"^[A-Za-z0-9_-]{10,128}$")
    sheet_name: str = Field(min_length=1, max_length=100)
    cell: str = Field(pattern=r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")
    credential_env: str = Field(pattern=r"^SHEETS_SERVICE_ACCOUNT_[1-5]$")

    @field_validator("sheet_name")
    @classmethod
    def safe_title(cls, value):
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Invalid sheet name")
        return value


class CalendarConnection(NativeConnection):
    kind: Literal["google_calendar"]
    calendar_id: str = Field(pattern=r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+$", max_length=254)
    minutes: int = Field(ge=5, le=1440)
    credential_env: str = Field(pattern=r"^CALENDAR_SERVICE_ACCOUNT_[1-5]$")


class WooCommerceConnection(NativeConnection):
    kind: Literal["woocommerce"]
    store_url: str = Field(min_length=1, max_length=500)
    product_id: int = Field(ge=1, le=2**53 - 1)

    @field_validator("store_url")
    @classmethod
    def valid_base(cls, value):
        parts = urlsplit(value)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.port not in {None, 443}
            or any(c.isspace() or ord(c) < 32 or c in "?#\\" for c in value)
            or not re.fullmatch(r"/?(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]*/?", parts.path)
        ):
            raise ValueError(
                "Expected an HTTPS store base URL with no credentials, query or fragment"
            )
        return value.rstrip("/")


_NATIVE = {
    "google_sheets": SheetsConnection,
    "google_calendar": CalendarConnection,
    "woocommerce": WooCommerceConnection,
}


def configured_connections():
    raw = os.getenv("REST_CONNECTIONS", "[]") or "[]"
    try:
        if len(raw) > 32000:
            raise ValueError
        entries = json.loads(raw)
        if not isinstance(entries, list) or len(entries) > 20:
            raise ValueError
        catalog = []
        for row in entries:
            if not isinstance(row, dict):
                raise ValueError
            kind = row.get("kind")
            if kind is None and "kind" not in row:
                model = Connection
            elif isinstance(kind, str) and kind in _NATIVE:
                model = _NATIVE[kind]
            else:
                raise ValueError
            catalog.append(model.model_validate(row))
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
    if not _gate.acquire(blocking=False):
        raise HTTPException(503, "REST_CONNECTION_BUSY")
    try:
        if isinstance(connection, SheetsConnection):
            from .sheets_connector import read_cell

            return read_cell(connection)
        if isinstance(connection, CalendarConnection):
            from .business_connectors import calendar_available

            return calendar_available(connection)
        if isinstance(connection, WooCommerceConnection):
            from .business_connectors import product_in_stock

            return product_in_stock(connection)
        return execute_rest(connection)
    finally:
        _gate.release()


def execute_rest(connection):
    token = os.getenv(connection.token_env, "") if connection.token_env else ""
    if connection.token_env and (
        not token or len(token) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in token)
    ):
        raise HTTPException(503, "REST_CONNECTION_CREDENTIAL_UNAVAILABLE")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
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


def public_connection(connection):
    if isinstance(connection, SheetsConnection):
        field, credential = "approved cell", True
    elif isinstance(connection, CalendarConnection):
        field, credential = "calendar available", True
    elif isinstance(connection, WooCommerceConnection):
        field, credential = "product in stock", False
    else:
        return {
            "id": connection.id,
            "name": connection.name,
            "field": connection.field,
            "credential_required": bool(connection.token_env),
        }
    return {
        "id": connection.id,
        "name": connection.name,
        "field": field,
        "credential_required": credential,
        "kind": connection.kind,
        **({"public_read": connection.public_read.model_dump()} if connection.public_read else {}),
    }


@router.get("/rest-connections")
def catalog(scope=Depends(project_scope), db=Depends(database)):
    return {"items": [public_connection(c) for c in project_connections(scope, db)]}


@router.post("/rest-connections/{connection_id}/test")
def test_connection(connection_id: str, scope=Depends(project_scope), db=Depends(database)):
    connection = connection_for(scope, db, connection_id)
    db.commit()  # Release the DB connection before external I/O.
    return {"value": execute(connection)}
