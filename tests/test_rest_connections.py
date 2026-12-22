import json

import pytest
from platform_api import remote, rest_connections
from platform_api.database import PublicWorkspace, WorkflowRun
from sqlalchemy import func, select
from test_foundation import auth

ROOT = "/v1/projects/cedar"


def config(monkeypatch, **overrides):
    row = {
        "id": "status",
        "project_id": "cedar",
        "name": "Service status",
        "url": "https://api.example.test/status",
        "field": "available",
        "token_env": "REST_TOKEN_1",
    }
    monkeypatch.setenv("REST_CONNECTIONS", json.dumps([row | overrides]))
    monkeypatch.setenv("REST_TOKEN_1", "synthetic-secret")
    return row | overrides


def test_scoped_catalog_and_single_scalar_live_test(setup, monkeypatch):
    client, app = setup
    owner, analyst = auth(client), auth(client, "harbor")
    row = config(monkeypatch)
    calls = []

    def fetch(url, **kwargs):
        calls.append((url, kwargs))
        return 200, "application/json; charset=utf-8", b'{"available":true,"hidden":"private"}', url

    monkeypatch.setattr(rest_connections, "fetch", fetch)
    path = ROOT + "/rest-connections"
    response = client.get(path, headers=owner)
    assert response.json() == {
        "items": [
            {
                "id": "status",
                "name": "Service status",
                "field": "available",
                "credential_required": True,
            }
        ]
    }
    assert not calls and row["url"] not in response.text and "synthetic-secret" not in response.text
    assert client.get(path, headers=analyst).status_code == 404
    assert client.post(path + "/missing/test", headers=owner).status_code == 404
    result = client.post(path + "/status/test", headers=owner)
    assert result.json() == {"value": True}
    assert calls == [
        (
            row["url"],
            {
                "headers": {
                    "Accept": "application/json",
                    "Authorization": "Bearer synthetic-secret",
                },
                "allow_redirects": False,
                "max_bytes": 65536,
            },
        )
    ]
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(WorkflowRun)) == 0
    monkeypatch.setenv("PUBLIC_WORKSPACE_RUNTIME", "managed")
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
    assert client.post(path + "/status/test", headers=owner).status_code == 403
    assert len(calls) == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.test/a",
        "https://u:p@api.example.test/a",
        "https://api.example.test/a?token=x",
        "https://api.example.test:444/a",
    ],
)
def test_invalid_catalog_is_not_executed(setup, monkeypatch, url):
    client, _ = setup
    owner = auth(client)
    config(monkeypatch, url=url)
    assert client.get(ROOT + "/rest-connections", headers=owner).status_code == 503


def test_workflow_rest_live_only_and_never_public(setup, monkeypatch):
    client, _ = setup
    owner = auth(client)
    config(monkeypatch)
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        return 200, "application/json", b'{"available":true}', url

    monkeypatch.setattr(rest_connections, "fetch", fetch)
    body = {
        "name": "Read service",
        "nodes": [
            {"type": "rest_lookup", "key": "available", "arguments": {"connection_id": "status"}},
            {"type": "branch", "key": "available", "equals": True, "target": 2, "else_target": 3},
            {
                "type": "message",
                "key": "reply",
                "arguments": {"value": "Available"},
                "next_target": 4,
            },
            {"type": "message", "key": "reply", "arguments": {"value": "Unavailable"}},
            {"type": "end"},
        ],
    }
    created = client.post(ROOT + "/workflows", headers=owner, json=body)
    assert created.status_code == 201, created.text
    workflow = created.json()["id"]
    assert not client.get(ROOT + "/workflow-choices", headers=owner).json()["items"]
    url = ROOT + f"/workflows/{workflow}/runs"
    dry = client.post(
        url, headers=owner, json={"version": 1, "idempotency_key": "rest-dry-1", "dry_run": True}
    ).json()
    assert dry["state"] == "failed" and dry["trace"][-1]["error"] == "REST_LOOKUP_SKIPPED_DRY_RUN"
    assert not calls
    live = client.post(
        url, headers=owner, json={"version": 1, "idempotency_key": "rest-live-1", "dry_run": False}
    ).json()
    assert live["state"] == "succeeded", live
    assert live["variables"]["reply"] == "Available" and len(calls) == 1
    body["nodes"][0]["arguments"]["connection_id"] = "$url"
    assert client.post(ROOT + "/workflows", headers=owner, json=body).status_code == 422


def test_response_projection_and_no_redirect(monkeypatch):
    row = config(monkeypatch)
    connection = rest_connections.Connection.model_validate(row)
    monkeypatch.setattr(
        rest_connections,
        "fetch",
        lambda *a, **k: (200, "application/json", b'{"available":"synthetic-secret"}', ""),
    )
    with pytest.raises(rest_connections.HTTPException, match="REST_CONNECTION_RESPONSE_INVALID"):
        rest_connections.execute(connection)

    class Redirect:
        status = 302

        def getheader(self, key, default=""):
            return "https://api.example.test/elsewhere"

    class FakeConnection:
        def __init__(self, *args):
            pass

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return Redirect()

        def close(self):
            pass

    monkeypatch.setattr(remote, "public_address", lambda host: "8.8.8.8")
    monkeypatch.setattr(remote, "PinnedHTTPS", FakeConnection)
    with pytest.raises(remote.RemoteError, match="redirects are not followed"):
        remote.fetch(row["url"], allow_redirects=False)
