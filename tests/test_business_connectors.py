import json
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from platform_api import business_connectors, rest_connections
from platform_api.database import PublicWorkspace
from test_foundation import auth

CAL = {
    "kind": "google_calendar",
    "id": "calendar",
    "project_id": "cedar",
    "name": "Availability",
    "calendar_id": "synthetic@group.calendar.google.com",
    "minutes": 30,
    "credential_env": "CALENDAR_SERVICE_ACCOUNT_1",
}
STORE = {
    "kind": "woocommerce",
    "id": "inventory",
    "project_id": "cedar",
    "name": "Inventory",
    "store_url": "https://shop.example.test/store/",
    "product_id": 42,
}
PATH = "/v1/projects/cedar/rest-connections"


def test_mixed_catalog_and_boolean_results(setup, monkeypatch):
    client, app = setup
    owner, other = auth(client), auth(client, "harbor")
    monkeypatch.setenv("REST_CONNECTIONS", json.dumps([CAL, STORE]))
    calls = []
    auth_calls = []

    def token(slot, **kwargs):
        auth_calls.append((slot, kwargs))
        return "synthetic-access"

    def fetch(url, **kwargs):
        calls.append(url)
        assert kwargs["allow_redirects"] is False
        if url == business_connectors.CALENDAR_URL:
            assert kwargs["method"] == "POST" and kwargs["max_bytes"] == 65536
            assert kwargs["headers"]["Authorization"] == "Bearer synthetic-access"
            request = json.loads(kwargs["body"])
            assert request["items"] == [{"id": CAL["calendar_id"]}]
            assert request["groupExpansionMax"] == request["calendarExpansionMax"] == 1
            assert datetime.fromisoformat(request["timeMax"]) - datetime.fromisoformat(
                request["timeMin"]
            ) == timedelta(minutes=30)
            busy = (
                []
                if len(calls) == 1
                else [{"start": request["timeMin"], "end": request["timeMax"]}]
            )
            payload = {"calendars": {CAL["calendar_id"]: {"busy": busy}}}
        else:
            assert (
                url
                == "https://shop.example.test/store/wp-json/wc/store/v1/products/42?_fields=id,is_in_stock,is_password_protected"
            )
            assert kwargs["max_bytes"] == 16384 and kwargs["headers"] == {
                "Accept": "application/json"
            }
            payload = {
                "id": 42,
                "is_in_stock": False,
                "is_password_protected": False,
                "extra": "ignored",
            }
        return 200, "application/json", json.dumps(payload).encode(), url

    monkeypatch.setattr(business_connectors, "access_token", token)
    monkeypatch.setattr(business_connectors, "fetch", fetch)
    result = client.get(PATH, headers=owner)
    assert result.status_code == 200
    assert result.json()["items"] == [
        {
            "id": "calendar",
            "name": "Availability",
            "kind": "google_calendar",
            "field": "calendar available",
            "credential_required": True,
        },
        {
            "id": "inventory",
            "name": "Inventory",
            "kind": "woocommerce",
            "field": "product in stock",
            "credential_required": False,
        },
    ]
    assert CAL["calendar_id"] not in result.text and STORE["store_url"] not in result.text
    assert client.get(PATH, headers=other).status_code == 404
    assert not calls and not auth_calls
    assert client.post(PATH + "/calendar/test", headers=owner).json() == {"value": True}
    assert client.post(PATH + "/calendar/test", headers=owner).json() == {"value": False}
    assert client.post(PATH + "/inventory/test", headers=owner).json() == {"value": False}
    assert (
        auth_calls
        == [
            (
                CAL["credential_env"],
                {"scope": business_connectors.CALENDAR_SCOPE, "error_prefix": "CALENDAR"},
            )
        ]
        * 2
    )
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
    assert client.post(PATH + "/inventory/test", headers=owner).status_code == 403
    assert len(calls) == 3


@pytest.mark.parametrize(
    "row",
    [
        CAL | {"calendar_id": "primary"},
        CAL | {"minutes": 0},
        CAL | {"minutes": 1441},
        CAL | {"minutes": "30"},
        CAL | {"credential_env": "SHEETS_SERVICE_ACCOUNT_1"},
        STORE | {"product_id": 0},
        STORE | {"product_id": True},
        STORE | {"store_url": "https://shop.example.test?key=secret"},
        STORE | {"store_url": "https://user:password@shop.example.test"},
        STORE | {"store_url": "https://shop.example.test/../admin"},
        STORE | {"store_url": "https://shop.example.test:8443"},
        STORE | {"kind": ["woocommerce"]},
    ],
)
def test_invalid_catalog(monkeypatch, row):
    monkeypatch.setenv("REST_CONNECTIONS", json.dumps([row]))
    with pytest.raises(HTTPException, match="REST_CONNECTION_CONFIGURATION_INVALID"):
        rest_connections.configured_connections()


@pytest.mark.parametrize(
    "payload,code",
    [
        ({"calendars": {}}, "CALENDAR_RESPONSE_INVALID"),
        (
            {"calendars": {CAL["calendar_id"]: {"errors": [{"reason": "notFound"}], "busy": []}}},
            "CALENDAR_AVAILABILITY_UNAVAILABLE",
        ),
        (
            {"calendars": {CAL["calendar_id"]: {"busy": [{"start": "bad", "end": "bad"}]}}},
            "CALENDAR_RESPONSE_INVALID",
        ),
        (
            {"calendars": {CAL["calendar_id"]: {"busy": []}}, "groups": {"group": {}}},
            "CALENDAR_RESPONSE_INVALID",
        ),
    ],
)
def test_calendar_errors_not_reported_as_available(monkeypatch, payload, code):
    monkeypatch.setattr(business_connectors, "access_token", lambda *a, **kw: "token")
    monkeypatch.setattr(
        business_connectors,
        "fetch",
        lambda *a, **kw: (200, "application/json", json.dumps(payload).encode(), ""),
    )
    with pytest.raises(HTTPException, match=code):
        rest_connections.execute(rest_connections.CalendarConnection.model_validate(CAL))


@pytest.mark.parametrize(
    "payload",
    [
        {"id": 42, "is_in_stock": "false", "is_password_protected": False},
        {"id": 43, "is_in_stock": True, "is_password_protected": False},
        {"id": 42, "is_in_stock": True, "is_password_protected": True},
        {"id": 42, "is_in_stock": True},
    ],
)
def test_store_invalid_payload(monkeypatch, payload):
    monkeypatch.setattr(
        business_connectors,
        "fetch",
        lambda *a, **kw: (200, "application/json", json.dumps(payload).encode(), ""),
    )
    with pytest.raises(HTTPException, match="WOOCOMMERCE_RESPONSE_INVALID"):
        rest_connections.execute(rest_connections.WooCommerceConnection.model_validate(STORE))


def test_calendar_permission_invalidates_token(monkeypatch):
    monkeypatch.setattr(business_connectors, "access_token", lambda *a, **kw: "token")
    monkeypatch.setattr(
        business_connectors, "fetch", lambda *a, **kw: (401, "application/json", b"{}", "")
    )
    invalidated = []
    monkeypatch.setattr(business_connectors, "invalidate_token", invalidated.append)
    with pytest.raises(HTTPException, match="CALENDAR_ACCESS_DENIED"):
        rest_connections.execute(rest_connections.CalendarConnection.model_validate(CAL))
    assert invalidated == ["token"]


@pytest.mark.parametrize("row,handler", [(CAL, "calendar_available"), (STORE, "product_in_stock")])
def test_native_workflow_explicit_live_only(setup, monkeypatch, row, handler):
    client, _ = setup
    owner = auth(client)
    monkeypatch.setenv("REST_CONNECTIONS", json.dumps([row]))
    called = []

    def execute(connection):
        called.append(connection.id)
        return True

    monkeypatch.setattr(business_connectors, handler, execute)
    body = {
        "name": "Read approved source",
        "nodes": [
            {"type": "rest_lookup", "key": "available", "arguments": {"connection_id": row["id"]}},
            {"type": "end"},
        ],
    }
    created = client.post("/v1/projects/cedar/workflows", headers=owner, json=body)
    assert created.status_code == 201, created.text
    assert client.get("/v1/projects/cedar/workflow-choices", headers=owner).json()["items"] == []
    path = f"/v1/projects/cedar/workflows/{created.json()['id']}/runs"
    dry = client.post(
        path, headers=owner, json={"version": 1, "idempotency_key": "business-dry", "dry_run": True}
    ).json()
    assert dry["state"] == "failed" and not called
    live = client.post(
        path,
        headers=owner,
        json={"version": 1, "idempotency_key": "business-live", "dry_run": False},
    ).json()
    assert live["state"] == "succeeded" and live["variables"]["available"] is True
    assert called == [row["id"]]
