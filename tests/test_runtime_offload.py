"""Public tenants must not execute workload on the operator's platform."""

from uuid import uuid4

from platform_api import registration
from platform_api.database import (
    Assistant,
    Chunk,
    Document,
    Job,
    PublicAccount,
    PublicWorkspace,
    RuntimeConnection,
    User,
    WebhookDelivery,
    WebhookEndpoint,
    WebsiteWatch,
)
from platform_api.lexical import backfill_once
from platform_api.webhooks import deliver_once
from platform_api.website_sync import check_once
from platform_api.worker import run_once
from sqlalchemy import func, select
from test_foundation import auth
from test_integrations import enable, guest, publish
from test_knowledge import bot_id, upload_ready
from test_registration import configure


def test_public_signup_only_creates_control_plane(setup, monkeypatch):
    client, app = setup
    monkeypatch.delenv("PUBLIC_WORKSPACE_RUNTIME", raising=False)
    configure(monkeypatch)
    subject = str(uuid4())

    async def authenticate(path, payload):
        return {
            "user": {"id": subject, "email": payload["email"], "email_confirmed_at": "2026-11-01"}
        }

    monkeypatch.setattr(registration, "auth_request", authenticate)
    result = client.post(
        "/v1/sessions", json={"email": "new@example.test", "password": "synthetic-long-password"}
    )
    assert result.status_code == 201, result.text
    owner = {"Authorization": "Bearer " + result.json()["access_token"]}
    project = client.get("/v1/projects", headers=owner).json()["items"][0]
    assert project["runtime_required"] is True
    root = f"/v1/projects/{project['id']}"
    assert client.get(root + "/assistants", headers=owner).json()["items"] == []
    assert client.get(root + "/services", headers=owner).status_code == 403
    assert client.get("/v1/provider", headers=owner).status_code == 403
    assert (
        client.post(root + "/assistants", headers=owner, json={"name": "Heavy"}).status_code == 403
    )
    assert (
        client.put(
            root + "/runtime", headers=owner, json={"url": "https://chat.example.test"}
        ).json()["url"]
        == "https://chat.example.test"
    )
    with app.state.sessions() as db:
        assert db.get(RuntimeConnection, project["id"]).url == "https://chat.example.test"
        assert (
            db.scalar(
                select(func.count())
                .select_from(Assistant)
                .where(Assistant.project_id == project["id"])
            )
            == 0
        )
        assert db.scalar(select(func.count()).select_from(PublicAccount)) == 1


def test_existing_widget_revoked_and_legacy_export_preserved(setup, monkeypatch):
    client, app = setup
    monkeypatch.delenv("PUBLIC_WORKSPACE_RUNTIME", raising=False)
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    doc = upload_ready(client, app, owner, assistant, "Opening hours nine.")
    publish(client, owner, assistant)
    enable(client, owner, assistant)
    visitor = guest(client, assistant)
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
    assert client.post(f"/v1/public/assistants/{assistant}/sessions", json={}).status_code == 404
    assert client.post(root + "/chat", headers=visitor, json={"text": "hours"}).status_code == 403
    for path in ("/documents", "/provider/status", "/knowledge-health", "/search?q=hours"):
        assert client.get(root + path, headers=owner).status_code == 403
    for path, body in (
        ("/chat", {"text": "hours"}),
        ("/website-review", {"url": "https://example.test"}),
        ("/preview", {}),
        ("/provider/test", {}),
    ):
        assert client.post(root + path, headers=owner, json=body).status_code == 403
    assert (
        client.post(
            root + "/documents", headers=owner, files={"file": ("new.txt", b"new")}
        ).status_code
        == 403
    )
    for path in ("/bookings", "/services", "/workflows", "/analytics", "/tools", "/webhooks"):
        assert client.get("/v1/projects/cedar" + path, headers=owner).status_code == 403
    path = "/v1/projects/cedar/runtime"
    for url in (
        "javascript:alert(1)",
        "https://user:password@example.test",
        "https://example.test/?token=secret",
        "http://example.test",
        "https://example.test/#token",
    ):
        assert client.put(path, headers=owner, json={"url": url}).status_code == 422
    assert client.put(path, headers=owner, json={"url": "http://127.0.0.1:8000"}).status_code == 200
    assert (
        client.put(
            path, headers=auth(client, "harbor"), json={"url": "https://other.example"}
        ).status_code
        == 404
    )
    sources = client.get(path + "/legacy-sources", headers=owner).json()["items"]
    assert sources[0]["id"] == doc
    response = client.get(path + "/legacy-sources/" + doc, headers=owner)
    assert response.content == b"Opening hours nine."
    assert response.headers["content-disposition"].startswith("attachment")
    assert client.delete(path + "/legacy-sources/" + doc, headers=owner).status_code == 204
    with app.state.sessions() as db:
        assert not db.get(Document, doc)


def test_worker_skips_all_offloaded_work_but_trusted_sources_run(setup, monkeypatch):
    client, app = setup
    monkeypatch.delenv("PUBLIC_WORKSPACE_RUNTIME", raising=False)
    owner = auth(client)
    assistant = bot_id(client, owner)
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
        queued = Document(
            assistant_id=assistant,
            title="Queued",
            content_hash="q",
            content=b"private data",
            kind="txt",
        )
        ready = Document(
            assistant_id=assistant,
            title="Existing",
            content_hash="r",
            content=b"existing",
            kind="txt",
            status="ready",
        )
        db.add_all([queued, ready])
        db.flush()
        job = Job(document_id=queued.id)
        db.add(job)
        db.add(Chunk(document_id=ready.id, ordinal=0, page=1, text="private keyword"))
        watch = WebsiteWatch(
            document_id=ready.id, url="https://example.test", interval_hours=24, next_check=0
        )
        endpoint = WebhookEndpoint(
            project_id="cedar", url="https://example.test", secret="not-used"
        )
        db.add_all([watch, endpoint])
        db.flush()
        delivery = WebhookDelivery(endpoint_id=endpoint.id, event="test", payload="{}", due_at=0)
        db.add(delivery)
        db.flush()
        ids = (job.id, watch.id, delivery.id)
    assert not run_once(app.state.sessions)
    assert not backfill_once(app.state.sessions)
    assert not check_once(app.state.sessions)
    assert not deliver_once(app.state.sessions)
    with app.state.sessions() as db:
        assert db.get(Job, ids[0]).state == "queued"
        assert db.get(WebsiteWatch, ids[1]).checked_at == 0
        assert db.get(WebhookDelivery, ids[2]).state == "pending"
    # Trusted users can still run jobs; the public queue does not starve them.
    harbor = bot_id(client, auth(client, "harbor"), "harbor")
    with app.state.sessions.begin() as db:
        trusted = Document(
            assistant_id=harbor,
            title="Trusted",
            content_hash="trusted",
            content=b"Trusted content",
            kind="txt",
        )
        db.add(trusted)
        db.flush()
        db.add(Job(document_id=trusted.id))
        trusted_id = trusted.id
    assert run_once(app.state.sessions)
    with app.state.sessions() as db:
        assert db.get(Document, trusted_id).status == "ready"


def test_public_invite_cannot_create_local_operator_account(setup, monkeypatch):
    client, app = setup
    monkeypatch.delenv("PUBLIC_WORKSPACE_RUNTIME", raising=False)
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
    owner = auth(client)
    invitation = client.post(
        "/v1/projects/cedar/invitations",
        headers=owner,
        json={"email": "new@example.test", "role": "developer"},
    )
    assert invitation.status_code == 201, invitation.text
    result = client.post(
        "/v1/invitations/register",
        json={
            "email": "new@example.test",
            "password": "synthetic-long-password",
            "token": invitation.json()["token"],
        },
    )
    assert result.status_code == 403, result.text
    with app.state.sessions() as db:
        assert not db.scalar(select(User).where(User.email == "new@example.test"))
