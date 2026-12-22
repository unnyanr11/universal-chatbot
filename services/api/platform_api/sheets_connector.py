"""Native single-cell Sheets reads. Credentials and tokens remain in the runtime."""

import hashlib
import json
import os
import time
from collections import OrderedDict
from datetime import UTC, datetime
from threading import Lock
from types import SimpleNamespace
from urllib.parse import quote

from fastapi import HTTPException
from google.auth.exceptions import GoogleAuthError, TransportError
from google.oauth2 import service_account

from .remote import RemoteError, fetch

TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
_cache: OrderedDict[bytes, tuple[str, float]] = OrderedDict()
_lock = Lock()


def token_request(url, method="GET", body=None, headers=None, **kwargs):
    """Use the platform's bounded HTTPS transport; never follow credential redirects."""
    if url != TOKEN_URI or method != "POST":
        raise TransportError("Unexpected authorization destination")
    try:
        status, media, data, _ = fetch(
            url,
            method=method,
            body=body,
            headers=headers,
            allow_redirects=False,
            max_bytes=16384,
        )
        # Fail closed, even for retryable provider errors: at most one token request.
        if status != 200 or media.split(";", 1)[0].strip().lower() != "application/json":
            raise TransportError("Google authorization failed")
        return SimpleNamespace(status=status, data=data, headers={})
    except RemoteError:
        raise TransportError("Google authorization unavailable") from None


def access_token(slot, *, scope=SCOPE, error_prefix="SHEETS"):
    raw = os.getenv(slot, "")
    if not raw or len(raw) > 16384:
        raise HTTPException(503, f"{error_prefix}_CREDENTIAL_UNAVAILABLE")
    digest = hashlib.sha256((scope + "\0" + raw).encode()).digest()
    # All refreshes are serialized; only short-lived tokens, not credential objects,
    # are cached. A configuration change naturally invalidates a cache key.
    with _lock:
        cached = _cache.get(digest)
        if cached and cached[1] > time.monotonic():
            _cache.move_to_end(digest)
            return cached[0]
        _cache.pop(digest, None)
        try:
            info = json.loads(raw)
            if (
                not isinstance(info, dict)
                or info.get("type") != "service_account"
                or info.get("token_uri") != TOKEN_URI
                or info.get("universe_domain", "googleapis.com") != "googleapis.com"
            ):
                raise ValueError
            credentials = service_account.Credentials.from_service_account_info(
                info, scopes=[scope], always_use_jwt_access=False
            )
            credentials.refresh(token_request)
            token = credentials.token
            if (
                not isinstance(token, str)
                or not token
                or len(token) > 4096
                or any(ord(char) < 33 or ord(char) > 126 for char in token)
                or credentials.expiry is None
            ):
                raise ValueError
            expiry = credentials.expiry
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=UTC)
            remaining = (expiry - datetime.now(UTC)).total_seconds()
            if remaining <= 0:
                raise ValueError
            if remaining > 120:
                _cache[digest] = (token, time.monotonic() + min(remaining - 120, 3480))
                while len(_cache) > 5:
                    _cache.popitem(last=False)
            return token
        except (
            GoogleAuthError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OverflowError,
            RecursionError,
        ):
            raise HTTPException(502, f"{error_prefix}_AUTHORIZATION_FAILED") from None


def invalidate_token(token):
    with _lock:
        for key, (value, _) in list(_cache.items()):
            if value == token:
                _cache.pop(key, None)


def read_cell(connection):
    token = access_token(connection.credential_env)
    # Both endpoints are hardcoded. Quote the sheet title and explicit single-cell
    # range, so a title resembling a named range cannot expand the request.
    title = connection.sheet_name.replace("'", "''")
    cell_range = quote(f"'{title}'!{connection.cell}:{connection.cell}", safe="")
    url = (
        f"https://sheets.googleapis.com/v4/spreadsheets/{connection.spreadsheet_id}"
        f"/values/{cell_range}?valueRenderOption=UNFORMATTED_VALUE&fields=values"
    )
    try:
        status, media, payload, _ = fetch(
            url,
            headers={"Accept": "application/json", "Authorization": "Bearer " + token},
            allow_redirects=False,
            max_bytes=65536,
        )
        if status in (401, 403):
            # Revocation or permission failure must be visible. Do not retry automatically.
            invalidate_token(token)
            raise HTTPException(502, "SHEETS_ACCESS_DENIED")
        if status != 200 or media.split(";", 1)[0].strip().lower() != "application/json":
            raise ValueError
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError
        rows = data.get("values")
        if rows is None or rows == [] or rows == [[]]:
            raise HTTPException(422, "SHEETS_CELL_EMPTY")
        if (
            not isinstance(rows, list)
            or len(rows) != 1
            or not isinstance(rows[0], list)
            or len(rows[0]) != 1
        ):
            raise ValueError
        value = rows[0][0]
        # Sheets represents numeric values as doubles; only exact safe whole
        # numbers are supported by Studio's typed workflow variables.
        if type(value) is float and value.is_integer() and abs(value) <= 2**53 - 1:
            value = int(value)
        if (
            type(value) not in (bool, int, str)
            or (type(value) is int and abs(value) > 2**53 - 1)
            or (type(value) is str and len(value) > 1000)
            or token in str(value)
        ):
            raise ValueError
        return value
    except (RemoteError, ValueError, KeyError, RecursionError, UnicodeError):
        raise HTTPException(502, "SHEETS_RESPONSE_INVALID") from None
