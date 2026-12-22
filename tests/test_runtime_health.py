import time

from platform_api.database import ArchivedDocument, Document, Job, PublicWorkspace
from platform_api.resource_guard import Pressure
from test_foundation import auth
from test_knowledge import bot_id


def test_runtime_health_snapshot_counts_only_current_assistant(setup, monkeypatch):
    client, app = setup
    owner, analyst = auth(client), auth(client, "harbor")
    assistant = bot_id(client, owner)
    other = bot_id(client, analyst, "harbor")
    now = int(time.time())
    monkeypatch.setattr(
        "platform_api.runtime_health.guard.snapshot", lambda: Pressure(120, 1024, 55)
    )
    monkeypatch.setenv("RUNTIME_RESOURCE_GUARD", "1")
    monkeypatch.setenv("QUERY_EMBED_CACHE", "1")

    class NoProvider:
        async def check(self):
            raise AssertionError("Snapshot must not call the provider")

    app.state.provider = NoProvider()
    with app.state.sessions.begin() as db:
        for i, (status, state, lease, warning, archived, bot) in enumerate(
            [
                ("ready", "succeeded", 0, "", False, assistant),
                ("ready", "succeeded", 0, "Lexical only", False, assistant),
                ("queued", "queued", 0, "", False, assistant),
                ("queued", "running", now + 300, "", False, assistant),
                ("queued", "running", now - 300, "", False, assistant),
                ("failed", "failed", 0, "Failed", False, assistant),
                ("ready", "succeeded", 0, "", True, assistant),
                ("ready", "succeeded", 0, "", False, other),
                ("queued", None, 0, "", False, assistant),
            ]
        ):
            doc = Document(
                assistant_id=bot,
                title="Private source",
                content_hash=f"hash{i}",
                content=b"private",
                kind="txt",
                status=status,
                error=warning,
            )
            db.add(doc)
            db.flush()
            if state is not None:
                db.add(Job(document_id=doc.id, state=state, lease_until=lease))
            if archived:
                db.add(ArchivedDocument(document_id=doc.id))

    root = f"/v1/assistants/{assistant}/runtime-health"
    result = client.get(root, headers=owner)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    data = result.json()
    assert data["indexing"] == {
        "ready": 2,
        "failed": 1,
        "processing": 1,
        "queued": 1,
        "awaiting_retry": 1,
        "unknown": 1,
        "total": 7,
        "ready_with_warning": 1,
    }
    assert data["resources"]["reasons"] == ["cpu"]
    assert data["guard_enabled"] and data["optimizations"]["query_embedding_cache"]
    assert "Private source" not in result.text
    assert client.get(root).status_code == 401
    assert client.get(root, headers=analyst).status_code == 404
    assert client.get(f"/v1/assistants/{other}/runtime-health", headers=analyst).status_code == 403
    monkeypatch.setenv("PLATFORM_MODE", "control-plane")
    assert client.get(root, headers=owner).status_code == 403
    monkeypatch.setenv("PLATFORM_MODE", "runtime")
    monkeypatch.setenv("PUBLIC_WORKSPACE_RUNTIME", "managed")
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
    assert client.get(root, headers=owner).status_code == 403
