"""Offline routing acceptance, credential isolation and conservative request caps."""

import asyncio
import json

import httpx
import pytest
from cryptography.fernet import Fernet
from platform_api.cloud import CloudProvider
from platform_api.database import (
    AssistantBackupProvider,
    AssistantProvider,
    Membership,
    PublicWorkspace,
)
from platform_api.inference import ProviderUnavailable
from platform_api.providers import open_secret, unseal
from test_foundation import auth
from test_knowledge import bot_id, upload_ready
from test_providers import wire


def setup_connections(client, owner, root):
    for path, model, key in [
        ("/provider", "primary-model", "primary-secret-key"),
        ("/provider/backup", "backup-model", "backup-secret-key"),
    ]:
        response = client.put(
            root + path,
            headers=owner,
            json={
                "provider": "nvidia",
                "model": model,
                "revision": 0,
                "api_key": key,
                "allow_external": True,
            },
        )
        assert response.status_code == 200, response.text
        assert key not in response.text


def ask(client, owner, root, **changes):
    return client.post(
        root + "/chat",
        headers=owner,
        json={"text": "How long is the warranty?", "mode": "auto", **changes},
    )


@pytest.mark.parametrize(
    "status,expected_mode,expected_models",
    [
        (200, "model", ["primary-model"]),
        (429, "backup", ["primary-model", "backup-model"]),
        (503, "backup", ["primary-model", "backup-model"]),
        (401, "extractive", ["primary-model"]),
        (400, "extractive", ["primary-model"]),
    ],
)
def test_routes_only_eligible_failures(setup, monkeypatch, status, expected_mode, expected_models):
    client, app = setup
    monkeypatch.setenv("PROVIDER_SECRET_KEY", Fernet.generate_key().decode())
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.")
    setup_connections(client, owner, root)
    sent = []

    def handler(request):
        body = json.loads(request.content)
        model = body["model"]
        sent.append(model)
        if model == "primary-model":
            assert request.headers["authorization"] == "Bearer primary-secret-key"
            if status != 200:
                return httpx.Response(status)
        else:
            assert request.headers["authorization"] == "Bearer backup-secret-key"
        return httpx.Response(200, json=wire("nvidia", False))

    monkeypatch.setattr(
        "platform_api.providers.CloudProvider",
        lambda *args, **kw: CloudProvider(*args, **kw, transport=httpx.MockTransport(handler)),
    )
    response = ask(client, owner, root)
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == expected_mode
    assert response.json()["citations"]
    assert sent == expected_models
    assert client.get(root + "/usage", headers=owner).json()["attempts_today"] == len(sent)


def test_budget_explicit_mode_and_backup_revocation(setup, monkeypatch):
    client, app = setup
    monkeypatch.setenv("PROVIDER_SECRET_KEY", Fernet.generate_key().decode())
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.")
    setup_connections(client, owner, root)
    sent = []

    def handler(request):
        model = json.loads(request.content)["model"]
        sent.append(model)
        return httpx.Response(503)

    monkeypatch.setattr(
        "platform_api.providers.CloudProvider",
        lambda *args, **kw: CloudProvider(*args, **kw, transport=httpx.MockTransport(handler)),
    )
    assert (
        client.put(
            root + "/usage", headers=owner, json={"daily_limit": 1, "revision": 0}
        ).status_code
        == 200
    )
    assert ask(client, owner, root).json()["mode"] == "extractive"
    assert sent == ["primary-model"]
    assert (
        client.put(
            root + "/usage", headers=owner, json={"daily_limit": 10, "revision": 1}
        ).status_code
        == 200
    )
    assert ask(client, owner, root, mode="model").status_code == 503
    assert sent == ["primary-model", "primary-model"]

    def revoked(request):
        model = json.loads(request.content)["model"]
        sent.append(model)
        with app.state.sessions.begin() as db:
            db.delete(db.get(AssistantBackupProvider, assistant))
        return httpx.Response(503)

    monkeypatch.setattr(
        "platform_api.providers.CloudProvider",
        lambda *args, **kw: CloudProvider(*args, **kw, transport=httpx.MockTransport(revoked)),
    )
    assert ask(client, owner, root).json()["mode"] == "extractive"
    assert sent == ["primary-model"] * 3


def test_backup_credentials_separate_and_public_policy(setup, monkeypatch):
    client, app = setup
    monkeypatch.setenv("PROVIDER_SECRET_KEY", Fernet.generate_key().decode())
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    backup = root + "/provider/backup"
    assert client.get(backup, headers=owner).json()["inherited"]
    assert client.post(backup + "/test", headers=owner).status_code == 409
    setup_connections(client, owner, root)
    with app.state.sessions() as db:
        primary = db.get(AssistantProvider, assistant)
        alternate = db.get(AssistantBackupProvider, assistant)
        assert unseal(alternate) == "backup-secret-key"
        with pytest.raises(ProviderUnavailable):
            open_secret(assistant, alternate.encrypted_key)
        with pytest.raises(ProviderUnavailable):
            open_secret(assistant + ":backup", primary.encrypted_key)
    assert client.get(backup, headers=auth(client, "harbor")).status_code == 404
    assert client.delete(backup + "?revision=0", headers=owner).status_code == 409
    with app.state.sessions.begin() as db:
        db.get(Membership, ("cedar", "cedar")).role = "developer"
    assert client.delete(backup + "?revision=1", headers=owner).status_code == 403
    with app.state.sessions.begin() as db:
        db.get(Membership, ("cedar", "cedar")).role = "owner"
        db.add(PublicWorkspace(organization_id="cedar"))
    assert client.get(backup, headers=owner).status_code == 403
    monkeypatch.setenv("PUBLIC_WORKSPACE_RUNTIME", "managed")
    assert (
        client.put(
            backup, headers=owner, json={"revision": 1, "provider": "ollama", "model": "local"}
        ).status_code
        == 403
    )
    assert client.delete(backup + "?revision=1", headers=owner).status_code == 204
    assert client.get(backup, headers=owner).json()["inherited"]


def test_backup_timeout_and_separate_test_request(setup, monkeypatch):
    client, app = setup
    monkeypatch.setenv("PROVIDER_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr("platform_api.routing.PRIMARY_WITH_BACKUP_SECONDS", 0.01)
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.")
    setup_connections(client, owner, root)
    calls = []

    class Model:
        def __init__(self, name, model, *args, **kwargs):
            self.model = model

        async def complete(self, prompt):
            calls.append(self.model)
            if self.model == "primary-model":
                await asyncio.sleep(1)
            return "Warranty is twelve months [1]."

    monkeypatch.setattr("platform_api.providers.CloudProvider", Model)
    assert client.post(root + "/provider/backup/test", headers=owner).status_code == 200
    assert ask(client, owner, root).json()["mode"] == "backup"
    assert calls == ["backup-model", "primary-model", "backup-model"]
    assert client.get(root + "/usage", headers=owner).json()["attempts_today"] == 3


def test_backup_does_not_seed_cache_or_send_removed_evidence(setup, monkeypatch):
    from test_integrations import publish

    client, app = setup
    monkeypatch.setenv("PROVIDER_SECRET_KEY", Fernet.generate_key().decode())
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    document = upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.")
    publish(client, owner, assistant)
    setup_connections(client, owner, root)
    sent = []
    remove = False

    def handler(request):
        model = json.loads(request.content)["model"]
        sent.append(model)
        if model == "primary-model":
            if remove:
                # Change the approved document visibility during the first attempt.
                from platform_api.database import Document

                with app.state.sessions.begin() as db:
                    db.get(Document, document).status = "failed"
            return httpx.Response(503)
        return httpx.Response(200, json=wire("nvidia", False))

    monkeypatch.setattr(
        "platform_api.providers.CloudProvider",
        lambda *args, **kw: CloudProvider(*args, **kw, transport=httpx.MockTransport(handler)),
    )
    assert ask(client, owner, root).json()["mode"] == "backup"
    assert ask(client, owner, root).json()["mode"] == "backup"
    assert sent == ["primary-model", "backup-model"] * 2
    remove = True
    result = ask(client, owner, root).json()
    assert result["mode"] == "extractive"
    assert not result["citations"]
    assert sent == ["primary-model", "backup-model"] * 2 + ["primary-model"]


@pytest.mark.parametrize(
    "question,expected",
    [
        ("How long is the warranty?", True),
        ("What is the return period?", True),
        ("What is the warranty and return period?", False),
        ("How do I compare warranty plans?", False),
        ("Why is my warranty invalid?", False),
        ("What if the warranty expires?", False),
        ("What is the warranty? Explain it.", False),
        ("What is the warranty?\n", True),
        ("¿Qué es la garantía?", False),
    ],
)
def test_economy_question_heuristic(question, expected):
    from platform_api.routing import simple_question

    evidence = [{"text": "Warranty lasts twelve months."}]
    assert simple_question(question, evidence) is expected
    assert not simple_question(question, evidence * 2)


def test_economy_routing_and_shared_budget(setup, monkeypatch):
    from test_integrations import publish
    from test_token_usage import get_slots

    client, app = setup
    monkeypatch.setenv("PROVIDER_SECRET_KEY", Fernet.generate_key().decode())
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.")
    setup_connections(client, owner, root)
    sent = []
    alternate_status = 200

    def handler(request):
        model = json.loads(request.content)["model"]
        sent.append(model)
        if model == "backup-model" and alternate_status != 200:
            return httpx.Response(alternate_status)
        return httpx.Response(200, json=wire("nvidia", False))

    monkeypatch.setattr(
        "platform_api.providers.CloudProvider",
        lambda *args, **kw: CloudProvider(*args, **kw, transport=httpx.MockTransport(handler)),
    )

    def rates(slot, incoming, outgoing):
        row = next(item for item in get_slots(client, owner, root) if item["slot"] == slot)
        response = client.put(
            root + "/token-usage/" + slot,
            headers=owner,
            json={
                "revision": row["revision"],
                "rate_key": row["rate_key"],
                "input_rate": incoming,
                "output_rate": outgoing,
            },
        )
        assert response.status_code == 200, response.text

    rates("primary", 2, 4)
    rates("backup", 1, 2)
    publish(client, owner, assistant, reuse_answers=False)
    assert ask(client, owner, root).json()["mode"] == "model"
    publish(client, owner, assistant, routing_policy="economy", reuse_answers=False)
    assert ask(client, owner, root).json()["mode"] == "economy"
    assert (
        ask(client, owner, root, text="Why is the warranty twelve months?").json()["mode"]
        == "model"
    )
    assert ask(client, owner, root, mode="model").json()["mode"] == "model"
    rates("backup", 1, 5)
    assert ask(client, owner, root).json()["mode"] == "model"
    rates("backup", 1, 2)
    alternate_status = 503
    assert ask(client, owner, root).json()["mode"] == "model"
    alternate_status = 401
    assert ask(client, owner, root).json()["mode"] == "extractive"
    assert sent == [
        "primary-model",
        "backup-model",
        "primary-model",
        "primary-model",
        "primary-model",
        "backup-model",
        "primary-model",
        "backup-model",
    ]
    # Both models consume the same assistant allowance; auth failures never
    # cause a second attempt and a depleted allowance admits no new request.
    usage = client.get(root + "/usage", headers=owner).json()
    assert usage["attempts_today"] == len(sent)
    response = client.put(
        root + "/usage",
        headers=owner,
        json={"revision": usage["revision"], "daily_limit": len(sent)},
    )
    assert response.status_code == 200, response.text
    assert ask(client, owner, root).json()["mode"] == "extractive"
    assert len(sent) == 8
