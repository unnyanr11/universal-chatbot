"""Bounded native availability reads; no calendar events, orders or writes."""

import json
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException

from .remote import RemoteError, fetch
from .sheets_connector import access_token, invalidate_token

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events.freebusy"
CALENDAR_URL = "https://www.googleapis.com/calendar/v3/freeBusy?fields=calendars,groups"


def _json_response(status, media, payload):
    if status != 200 or media.split(";", 1)[0].strip().lower() != "application/json":
        raise ValueError
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError
    return data


def calendar_available(connection):
    token = access_token(connection.credential_env, scope=CALENDAR_SCOPE, error_prefix="CALENDAR")
    start = datetime.now(UTC).replace(microsecond=0)
    end = start + timedelta(minutes=connection.minutes)
    body = json.dumps(
        {
            "timeMin": start.isoformat(),
            "timeMax": end.isoformat(),
            "timeZone": "UTC",
            "groupExpansionMax": 1,
            "calendarExpansionMax": 1,
            "items": [{"id": connection.calendar_id}],
        }
    ).encode()
    try:
        status, media, payload, _ = fetch(
            CALENDAR_URL,
            method="POST",
            body=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Authorization": "Bearer " + token,
            },
            allow_redirects=False,
            max_bytes=65536,
        )
        if status in (401, 403):
            invalidate_token(token)
            raise HTTPException(502, "CALENDAR_ACCESS_DENIED")
        data = _json_response(status, media, payload)
        calendars = data.get("calendars")
        if (
            data.get("groups", {}) != {}
            or not isinstance(calendars, dict)
            or set(calendars) != {connection.calendar_id}
        ):
            raise ValueError
        calendar = calendars[connection.calendar_id]
        if not isinstance(calendar, dict):
            raise ValueError
        if calendar.get("errors", []) != []:
            raise HTTPException(502, "CALENDAR_AVAILABILITY_UNAVAILABLE")
        busy = calendar.get("busy")
        if not isinstance(busy, list):
            raise ValueError
        for interval in busy:
            if not isinstance(interval, dict):
                raise ValueError
            a = datetime.fromisoformat(interval["start"])
            b = datetime.fromisoformat(interval["end"])
            if a.tzinfo is None or b.tzinfo is None or a >= b or b <= start or a >= end:
                raise ValueError
        return not busy
    except (
        RemoteError,
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
        UnicodeError,
        OverflowError,
    ):
        raise HTTPException(502, "CALENDAR_RESPONSE_INVALID") from None


def product_in_stock(connection):
    url = f"{connection.store_url}/wp-json/wc/store/v1/products/{connection.product_id}?_fields=id,is_in_stock,is_password_protected"
    try:
        status, media, payload, _ = fetch(
            url,
            headers={"Accept": "application/json"},
            allow_redirects=False,
            max_bytes=16384,
        )
        if status == 404:
            raise HTTPException(502, "WOOCOMMERCE_PRODUCT_UNAVAILABLE")
        data = _json_response(status, media, payload)
        if (
            type(data.get("id")) is not int
            or data["id"] != connection.product_id
            or data.get("is_password_protected") is not False
            or type(data.get("is_in_stock")) is not bool
        ):
            raise ValueError
        return data["is_in_stock"]
    except (RemoteError, ValueError, KeyError, TypeError, RecursionError, UnicodeError):
        raise HTTPException(502, "WOOCOMMERCE_RESPONSE_INVALID") from None
