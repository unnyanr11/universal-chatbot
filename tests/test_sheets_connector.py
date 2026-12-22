import base64
import json
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from platform_api import rest_connections, sheets_connector
from platform_api.database import PublicWorkspace
from test_foundation import auth

PATH = "/v1/projects/cedar/rest-connections"
ROW = {
    "id": "stock",
    "project_id": "cedar",
    "name": "Stock",
    "kind": "google_sheets",
    "spreadsheet_id": "synthetic_sheet_id",
    "sheet_name": "Owner's Stock",
    "cell": "B2",
    "credential_env": "SHEETS_SERVICE_ACCOUNT_1",
}


@pytest.fixture
def credential(monkeypatch):
    # Locally generated synthetic signing key; no Google credentials or requests.
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    info = {
        "type": "service_account",
        "client_email": "synthetic@example.test",
        "token_uri": sheets_connector.TOKEN_URI,
        "private_key": key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
        "private_key_id": "test-key",
    }
    monkeypatch.setenv(ROW["credential_env"], json.dumps(info))
    monkeypatch.setenv("REST_CONNECTIONS", json.dumps([ROW]))
    monkeypatch.setattr(sheets_connector, "_cache", sheets_connector.OrderedDict())
    return info


def test_native_catalog_authorization_cache_and_scope(setup, monkeypatch, credential):
    client, app = setup
    owner, other = auth(client), auth(client, "harbor")
    calls = []

    def fetch(url, **kwargs):
        calls.append((url, kwargs))
        assert kwargs["allow_redirects"] is False
        if url == sheets_connector.TOKEN_URI:
            assert kwargs["method"] == "POST" and kwargs["max_bytes"] == 16384
            form = parse_qs(kwargs["body"].decode())
            assert form["grant_type"] == ["urn:ietf:params:oauth:grant-type:jwt-bearer"]
            encoded = form["assertion"][0].split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
            assert claims["scope"] == sheets_connector.SCOPE
            assert claims["aud"] == sheets_connector.TOKEN_URI
            assert claims["iss"] == credential["client_email"]
            assert "sub" not in claims
            return (
                200,
                "application/json",
                b'{"access_token":"synthetic-access","expires_in":3600}',
                url,
            )
        parts = urlsplit(url)
        assert parts.netloc == "sheets.googleapis.com"
        assert unquote(parts.path).endswith("/values/'Owner''s Stock'!B2:B2")
        assert parse_qs(parts.query) == {
            "valueRenderOption": ["UNFORMATTED_VALUE"],
            "fields": ["values"],
        }
        assert kwargs["headers"]["Authorization"] == "Bearer synthetic-access"
        assert kwargs["max_bytes"] == 65536
        return 200, "application/json", b'{"values":[[12.0]]}', url

    monkeypatch.setattr(sheets_connector, "fetch", fetch)
    catalog = client.get(PATH, headers=owner)
    assert catalog.json() == {
        "items": [
            {
                "id": "stock",
                "name": "Stock",
                "field": "approved cell",
                "credential_required": True,
                "kind": "google_sheets",
            }
        ]
    }
    assert (
        ROW["spreadsheet_id"] not in catalog.text and credential["client_email"] not in catalog.text
    )
    assert client.get(PATH, headers=other).status_code == 404
    assert not calls
    assert client.post(PATH + "/stock/test", headers=owner).json() == {"value": 12}
    assert client.post(PATH + "/stock/test", headers=owner).json() == {"value": 12}
    assert [url for url, _ in calls].count(sheets_connector.TOKEN_URI) == 1
    assert len(calls) == 3
    # Configuration change invalidates the cached token and never sends an assertion to a different host.
    monkeypatch.setenv(
        ROW["credential_env"],
        json.dumps(credential | {"token_uri": "https://attacker.example/token"}),
    )
    result = client.post(PATH + "/stock/test", headers=owner)
    assert result.status_code == 502 and "SHEETS_AUTHORIZATION_FAILED" in result.text
    assert len(calls) == 3
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
    assert client.post(PATH + "/stock/test", headers=owner).status_code == 403
    assert len(calls) == 3


@pytest.mark.parametrize(
    "field,value",
    [
        ("cell", "A1:B50"),
        ("cell", "A0"),
        ("spreadsheet_id", "https://example.com"),
        ("credential_env", "REST_TOKEN_1"),
        ("sheet_name", "\nA\nB"),
    ],
)
def test_invalid_native_config(monkeypatch, field, value):
    monkeypatch.setenv("REST_CONNECTIONS", json.dumps([ROW | {field: value}]))
    with pytest.raises(HTTPException, match="REST_CONNECTION_CONFIGURATION_INVALID"):
        rest_connections.configured_connections()


@pytest.mark.parametrize(
    "payload,code",
    [
        (b'{"values":[]}', "SHEETS_CELL_EMPTY"),
        (b'{"values":[[1,2]]}', "SHEETS_RESPONSE_INVALID"),
        (b'{"values":[[1.5]]}', "SHEETS_RESPONSE_INVALID"),
        (b'{"values":[[9007199254740992]]}', "SHEETS_RESPONSE_INVALID"),
        (b'{"values":[["synthetic-access"]]}', "SHEETS_RESPONSE_INVALID"),
        (b'{"values":[[null]]}', "SHEETS_RESPONSE_INVALID"),
    ],
)
def test_invalid_cell_values(monkeypatch, payload, code):
    monkeypatch.setattr(sheets_connector, "access_token", lambda slot: "synthetic-access")
    monkeypatch.setattr(
        sheets_connector, "fetch", lambda *a, **k: (200, "application/json", payload, "")
    )
    with pytest.raises(HTTPException, match=code):
        rest_connections.execute(rest_connections.SheetsConnection.model_validate(ROW))


def test_explicit_live_workflow_only(setup, monkeypatch):
    client, _ = setup
    owner = auth(client)
    monkeypatch.setenv("REST_CONNECTIONS", json.dumps([ROW]))
    calls = []

    def read(connection):
        calls.append(connection.id)
        return True

    monkeypatch.setattr(sheets_connector, "read_cell", read)
    body = {
        "name": "Read Google Sheets",
        "nodes": [
            {"type": "rest_lookup", "key": "available", "arguments": {"connection_id": "stock"}},
            {"type": "end"},
        ],
    }
    created = client.post("/v1/projects/cedar/workflows", headers=owner, json=body)
    assert created.status_code == 201, created.text
    workflow = created.json()["id"]
    assert not client.get("/v1/projects/cedar/workflow-choices", headers=owner).json()["items"]
    url = f"/v1/projects/cedar/workflows/{workflow}/runs"
    dry = client.post(
        url, headers=owner, json={"version": 1, "idempotency_key": "sheets-dry", "dry_run": True}
    ).json()
    assert dry["state"] == "failed" and not calls
    live = client.post(
        url, headers=owner, json={"version": 1, "idempotency_key": "sheets-live", "dry_run": False}
    ).json()
    assert (
        live["state"] == "succeeded"
        and live["variables"]["available"] is True
        and calls == ["stock"]
    )


def test_permission_failure_invalidates_cached_token(monkeypatch):
    monkeypatch.setattr(sheets_connector, "access_token", lambda slot: "synthetic-access")
    monkeypatch.setattr(
        sheets_connector,
        "_cache",
        sheets_connector.OrderedDict(
            [(b"one", ("synthetic-access", 1000)), (b"two", ("other", 1000))]
        ),
    )
    monkeypatch.setattr(
        sheets_connector, "fetch", lambda *a, **k: (403, "application/json", b"{}", "")
    )
    with pytest.raises(HTTPException, match="SHEETS_ACCESS_DENIED"):
        rest_connections.execute(rest_connections.SheetsConnection.model_validate(ROW))
    assert list(sheets_connector._cache) == [b"two"]


def test_token_transport_never_redirects_or_retries(monkeypatch):
    calls = []

    def fetch(url, **kwargs):
        calls.append((url, kwargs))
        return 429, "application/json", b'{"error":"rate limit"}', url

    monkeypatch.setattr(sheets_connector, "fetch", fetch)
    with pytest.raises(sheets_connector.TransportError):
        sheets_connector.token_request("https://unapproved.example/token", method="POST")
    assert not calls
    with pytest.raises(sheets_connector.TransportError):
        sheets_connector.token_request(sheets_connector.TOKEN_URI, method="POST", body=b"synthetic")
    assert len(calls) == 1 and calls[0][1]["allow_redirects"] is False


def test_expired_token_is_not_reused(monkeypatch, credential):
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        payload = json.dumps({"access_token": f"token-{len(calls)}", "expires_in": 3600}).encode()
        return 200, "application/json", payload, url

    monkeypatch.setattr(sheets_connector, "fetch", fetch)
    first = sheets_connector.access_token(ROW["credential_env"])
    assert sheets_connector.access_token(ROW["credential_env"]) == first
    key = next(iter(sheets_connector._cache))
    sheets_connector._cache[key] = (first, -1)
    assert sheets_connector.access_token(ROW["credential_env"]) != first
    assert calls == [sheets_connector.TOKEN_URI, sheets_connector.TOKEN_URI]


def test_google_token_cache_is_scope_specific(monkeypatch, credential):
    from platform_api.business_connectors import CALENDAR_SCOPE

    scopes = []

    def fetch(url, **kwargs):
        encoded = parse_qs(kwargs["body"].decode())["assertion"][0].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        scopes.append(claims["scope"])
        return (
            200,
            "application/json",
            json.dumps({"access_token": f"token-{len(scopes)}", "expires_in": 3600}).encode(),
            url,
        )

    monkeypatch.setattr(sheets_connector, "fetch", fetch)
    slot = ROW["credential_env"]
    sheets = sheets_connector.access_token(slot)
    calendar = sheets_connector.access_token(slot, scope=CALENDAR_SCOPE, error_prefix="CALENDAR")
    assert sheets != calendar
    assert sheets_connector.access_token(slot) == sheets
    assert (
        sheets_connector.access_token(slot, scope=CALENDAR_SCOPE, error_prefix="CALENDAR")
        == calendar
    )
    assert scopes == [sheets_connector.SCOPE, CALENDAR_SCOPE]
