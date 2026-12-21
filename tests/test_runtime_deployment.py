"""Control-plane isolation and portable assistant configuration."""

from platform_api.database import Assistant, AssistantSettings, Document, PublicWorkspace
from platform_api.lexical import backfill_once
from platform_api.webhooks import deliver_once
from platform_api.website_sync import check_once
from platform_api.worker import run_once
from sqlalchemy import func, select
from test_foundation import auth
from test_integrations import enable, guest, publish
from test_knowledge import bot_id, upload_ready
from test_setup import installer


def test_control_plane_blocks_trusted_workload_and_stops_all_queue_queries(setup, monkeypatch):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "Old source remains available.")
    publish(client, owner, assistant)
    enable(client, owner, assistant)
    visitor = guest(client, assistant)
    monkeypatch.setenv("PLATFORM_MODE", "control-plane")
    monkeypatch.setenv("PUBLIC_WORKSPACE_RUNTIME", "managed")
    assert client.get("/v1/projects", headers=owner).json()["items"][0]["runtime_required"]
    assert client.get("/v1/provider", headers=owner).status_code == 403
    assert client.get(root + "/configuration", headers=owner).status_code == 403
    assert client.post(root + "/chat", headers=visitor, json={"text": "hello"}).status_code == 403
    assert client.post(f"/v1/public/assistants/{assistant}/sessions", json={}).status_code == 404
    assert (
        client.post("/v1/projects/cedar/assistants", headers=owner, json={"name": "No"}).status_code
        == 403
    )
    assert client.get("/v1/projects/cedar/runtime/legacy-sources", headers=owner).status_code == 200

    class NoDatabase:
        def begin(self):
            raise AssertionError("A disabled background job should not query the database")

    assert not run_once(NoDatabase(), maintenance=False)
    assert not backfill_once(NoDatabase())
    assert not deliver_once(NoDatabase())
    assert not check_once(NoDatabase())
    assert not run_once(app.state.sessions, maintenance=True)


def test_portable_profile_roundtrip_and_no_live_permissions(setup, monkeypatch):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    configuration = client.get(root + "/configuration", headers=owner).json()
    configuration["configuration"].update(
        {
            "name": "Portable FAQ",
            "allowed_domains": ["old.example.test"],
            "tone": "formal",
            "color": "#123456",
        }
    )
    saved = client.put(
        root + "/configuration",
        headers=owner,
        json={
            "revision": configuration["revision"],
            "configuration": configuration["configuration"],
        },
    )
    assert saved.status_code == 200
    upload_ready(client, app, owner, assistant, "Private old knowledge")
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
    path = "/v1/projects/cedar/runtime"
    response = client.get(path + "/legacy-profiles", headers=owner)
    assert response.status_code == 200
    profile = client.get(path + "/legacy-profiles/" + assistant, headers=owner).json()
    assert profile["name"] == "Portable FAQ"
    assert profile["allowed_domains"] == []
    assert profile["tone"] == "formal"
    assert profile["color"] == "#123456"
    assert "Private old knowledge" not in str(profile)
    assert set(profile) == set(configuration["configuration"])
    assert (
        client.get(
            path + "/legacy-profiles/" + assistant, headers=auth(client, "harbor")
        ).status_code
        == 404
    )
    assert client.post(path + "/import-profile", headers=owner, json=profile).status_code == 403
    # Simulate destination runtime on its existing owner-controlled workspace.
    monkeypatch.setenv("PUBLIC_WORKSPACE_RUNTIME", "managed")
    result = client.post(
        path + "/import-profile",
        headers=owner,
        json={**profile, "allowed_domains": ["untrusted.example.test"]},
    )
    assert result.status_code == 201, result.text
    new_id = result.json()["id"]
    assert new_id != assistant
    assert result.json()["status"] == "draft"
    with app.state.sessions() as db:
        assert db.get(AssistantSettings, new_id).published_version == 0
        assert (
            db.scalar(
                select(func.count()).select_from(Document).where(Document.assistant_id == new_id)
            )
            == 0
        )
    imported = client.get(f"/v1/assistants/{new_id}/configuration", headers=owner).json()
    assert imported["configuration"] == profile
    assert (
        client.post(
            path + "/import-profile", headers=owner, json={**profile, "api_key": "never-import-me"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            path + "/import-profile", headers=owner, json={**profile, "name": ""}
        ).status_code
        == 422
    )


def test_installer_service_plan_skips_unused_model_container():
    assert installer.deployment_services(
        {
            "PLATFORM_MODE": "control-plane",
            "OLLAMA_MODEL": "ignored",
            "OLLAMA_EMBED_MODEL": "ignored",
        }
    ) == ["db", "api", "worker"]
    assert installer.deployment_services(
        {"PLATFORM_MODE": "runtime", "OLLAMA_MODEL": "", "OLLAMA_EMBED_MODEL": ""}
    ) == ["db", "api", "worker"]
    assert installer.deployment_services(
        {"PLATFORM_MODE": "runtime", "OLLAMA_MODEL": "", "OLLAMA_EMBED_MODEL": "local-embeddings"}
    ) == ["db", "api", "worker", "ollama"]


def test_fresh_control_plane_bootstrap_has_no_starter_document_or_model(tmp_path, monkeypatch):
    from platform_api.app import create_app
    from platform_api.bootstrap import InitialOwner, initialize
    from platform_api.database import connect
    from platform_api.migrate import migrate

    monkeypatch.setenv("PLATFORM_MODE", "control-plane")
    monkeypatch.setenv("AI_PROVIDER", "not-a-valid-provider")
    url = f"sqlite:///{tmp_path / 'portal.db'}"
    migrate(url)
    engine, sessions = connect(url)
    result = initialize(
        sessions,
        InitialOwner(email="owner@example.test", name="Portal", password="synthetic-long-password"),
    )
    assert result == {"created": True, "document_id": None}
    with sessions() as db:
        assert not db.scalar(select(Assistant.id))
        assert not db.scalar(select(Document.id))
    app = create_app(url)
    assert app.state.provider is None
    assert app.state.answer_cache is None
    app.state.engine.dispose()
    engine.dispose()


def test_installer_control_plane_uses_only_essential_services(tmp_path, monkeypatch):
    import io
    import sys

    monkeypatch.setattr(installer, "ROOT", tmp_path)
    monkeypatch.setattr(installer.shutil, "which", lambda name: "/synthetic/docker")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "setup.py",
            "--deployment-mode",
            "control-plane",
            "--local",
            "--owner-email",
            "owner@example.test",
            "--organization",
            "Portal",
            "--password-stdin",
            "--no-browser",
        ],
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO("synthetic-long-password\n"))
    called = []

    def run(command, **kwargs):
        called.append((command, kwargs.get("data")))
        if "--status" in command:
            return '{"initialized": false}'
        if "--stdin" in command:
            return '{"created": true, "document_id": null}'
        return ""

    monkeypatch.setattr(installer, "run", run)
    installer.main()
    values = installer.read_config(tmp_path / ".env")
    assert values["PLATFORM_MODE"] == "control-plane"
    start = next(command for command, _ in called if "up" in command)
    assert start[-3:] == ["db", "api", "worker"]
    assert "ollama" not in start
    assert not any("pull" in command for command, _ in called)
    assert not any("synthetic-long-password" in " ".join(command) for command, _ in called)
    assert "synthetic-long-password" not in (tmp_path / ".env").read_text()
