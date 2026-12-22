import json
import threading

import pytest
from fastapi import HTTPException
from platform_api import public_lookups, rest_connections
from platform_api.database import IntegrationCounter, PublicWorkspace
from sqlalchemy import select
from test_conversation_workflows import chat
from test_foundation import auth
from test_integrations import enable, guest, publish
from test_knowledge import bot_id

PROJECT = "/v1/projects/cedar"
ROW = {
    "kind": "woocommerce",
    "id": "stock",
    "project_id": "cedar",
    "name": "Stock",
    "store_url": "https://shop.example.test",
    "product_id": 42,
    "public_read": {"daily_limit": 2, "cache_seconds": 30},
}


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setenv("REST_CONNECTIONS", json.dumps([ROW]))
    monkeypatch.setattr(public_lookups, "_cache", public_lookups.OrderedDict())
    monkeypatch.setattr(public_lookups, "_inflight", set())


def create(client, owner, *, nodes=None):
    body = {
        "name": "Public inventory",
        "nodes": nodes
        or [
            {"type": "rest_lookup", "key": "available", "arguments": {"connection_id": "stock"}},
            {"type": "branch", "key": "available", "equals": True, "target": 3, "else_target": 2},
            {
                "type": "message",
                "key": "reply",
                "arguments": {"value": "Out of stock"},
                "next_target": 4,
            },
            {"type": "message", "key": "reply", "arguments": {"value": "In stock"}},
            {"type": "end"},
        ],
    }
    response = client.post(PROJECT + "/workflows", headers=owner, json=body)
    assert response.status_code == 201, response.text
    return {"phrase": "Check stock", "workflow_id": response.json()["id"], "version": 1}


def counter(app):
    with app.state.sessions() as db:
        return list(
            db.scalars(
                select(IntegrationCounter.total).where(IntegrationCounter.key.like("public-read:%"))
            )
        )


def test_public_reads_are_cached_and_budgeted_across_visitors(setup, config, monkeypatch):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = "/v1/assistants/" + assistant
    trigger = create(client, owner)
    choices = client.get(PROJECT + "/workflow-choices", headers=owner).json()["items"]
    assert any(c["id"] == trigger["workflow_id"] and c["public_lookup"] for c in choices)
    catalog = client.get(PROJECT + "/rest-connections", headers=owner).json()["items"]
    assert catalog[0]["public_read"] == ROW["public_read"]
    publish(client, owner, assistant, workflow_triggers=[trigger])
    enable(client, owner, assistant)
    visitor, other = guest(client, assistant), guest(client, assistant)
    calls = []

    def execute(connection):
        calls.append((connection.id, threading.get_ident()))
        # The quota reservation is visible to another DB session before I/O.
        assert counter(app) == [len(calls)]
        return len(calls) == 1

    monkeypatch.setattr(rest_connections, "execute", execute)
    assert chat(client, root, visitor, "Check stock")["text"] == "In stock"
    assert chat(client, root, other, "Check stock")["text"] == "In stock"
    assert len(calls) == 1 and counter(app) == [1]
    # Expire the cache entry without waiting.
    public_lookups._cache.clear()
    assert chat(client, root, visitor, "Check stock")["text"] == "Out of stock"
    assert len(calls) == 2 and counter(app) == [2]
    public_lookups._cache.clear()
    assert "temporarily unavailable" in chat(client, root, other, "Check stock")["text"]
    assert len(calls) == 2 and counter(app) == [2]
    # Revocation must not serve a previously cached value.
    monkeypatch.setenv(
        "REST_CONNECTIONS", json.dumps([{k: v for k, v in ROW.items() if k != "public_read"}])
    )
    assert "could not continue" in chat(client, root, visitor, "Check stock")["text"]
    assert len(calls) == 2


def test_public_read_requires_opt_in_and_single_turn_exact_trigger(setup, config, monkeypatch):
    client, _ = setup
    owner = auth(client)
    root = "/v1/assistants/" + bot_id(client, owner)
    trigger = create(client, owner)
    current = client.get(root + "/configuration", headers=owner).json()

    def save(trigger):
        return client.put(
            root + "/configuration",
            headers=owner,
            json={
                "revision": current["revision"],
                "configuration": {**current["configuration"], "workflow_triggers": [trigger]},
            },
        )

    assert save({**trigger, "matching": "intent"}).status_code == 422
    collect = create(
        client,
        owner,
        nodes=[
            {"type": "rest_lookup", "key": "available", "arguments": {"connection_id": "stock"}},
            {"type": "collect", "key": "input"},
            {"type": "end"},
        ],
    )
    assert save(collect).status_code == 422
    ids = {
        x["id"] for x in client.get(PROJECT + "/workflow-choices", headers=owner).json()["items"]
    }
    assert collect["workflow_id"] not in ids
    monkeypatch.setenv(
        "REST_CONNECTIONS", json.dumps([{k: v for k, v in ROW.items() if k != "public_read"}])
    )
    assert save(trigger).status_code == 422
    assert trigger["workflow_id"] not in {
        x["id"] for x in client.get(PROJECT + "/workflow-choices", headers=owner).json()["items"]
    }


def test_unsafe_results_and_provider_failures_charge_but_never_leak(setup, config, monkeypatch):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = "/v1/assistants/" + assistant
    publish(client, owner, assistant, workflow_triggers=[create(client, owner)])
    enable(client, owner, assistant)
    visitor = guest(client, assistant)
    calls = []

    def execute(connection):
        calls.append(connection.id)
        if len(calls) == 1:
            return "private-value"
        raise HTTPException(502, "credential details")

    monkeypatch.setattr(rest_connections, "execute", execute)
    for _ in range(3):
        result = chat(client, root, visitor, "Check stock")
        assert "temporarily unavailable" in result["text"]
        assert "private-value" not in result["text"] and "credential" not in result["text"]
    assert len(calls) == 2 and counter(app) == [2]
    assert not public_lookups._cache


def test_managed_workspace_cannot_enable_public_reads(setup, config, monkeypatch):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    trigger = create(client, owner)
    publish(client, owner, assistant, workflow_triggers=[trigger])
    enable(client, owner, assistant)
    visitor = guest(client, assistant)
    monkeypatch.setenv("PUBLIC_WORKSPACE_RUNTIME", "managed")
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))

    def execute(_):
        pytest.fail("Managed public workspace contacted provider")

    monkeypatch.setattr(rest_connections, "execute", execute)
    assert (
        "could not continue"
        in chat(client, "/v1/assistants/" + assistant, visitor, "Check stock")["text"]
    )
    assert not counter(app)


@pytest.mark.parametrize(
    "policy",
    [
        {"daily_limit": 0, "cache_seconds": 30},
        {"daily_limit": 501, "cache_seconds": 30},
        {"daily_limit": 10, "cache_seconds": 0},
    ],
)
def test_invalid_public_policy(monkeypatch, policy):
    monkeypatch.setenv("REST_CONNECTIONS", json.dumps([ROW | {"public_read": policy}]))
    with pytest.raises(HTTPException, match="REST_CONNECTION_CONFIGURATION_INVALID"):
        rest_connections.configured_connections()


def test_generic_rest_cannot_opt_in(monkeypatch):
    row = {
        "id": "generic",
        "project_id": "cedar",
        "name": "Generic",
        "url": "https://api.example.test/status",
        "field": "status",
        "public_read": ROW["public_read"],
    }
    monkeypatch.setenv("REST_CONNECTIONS", json.dumps([row]))
    with pytest.raises(HTTPException, match="REST_CONNECTION_CONFIGURATION_INVALID"):
        rest_connections.configured_connections()


def test_revoked_during_provider_read_does_not_return_result(setup, config, monkeypatch):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = "/v1/assistants/" + assistant
    publish(client, owner, assistant, workflow_triggers=[create(client, owner)])
    enable(client, owner, assistant)
    visitor = guest(client, assistant)

    def execute(connection):
        assert counter(app) == [1]
        monkeypatch.setenv(
            "REST_CONNECTIONS",
            json.dumps([{k: v for k, v in ROW.items() if k != "public_read"}]),
        )
        return True

    monkeypatch.setattr(rest_connections, "execute", execute)
    result = chat(client, root, visitor, "Check stock")
    assert "temporarily unavailable" in result["text"] and "In stock" not in result["text"]
    assert counter(app) == [1]
