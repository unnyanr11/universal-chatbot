from platform_api.database import ArchivedDocument, Document
from test_foundation import auth
from test_knowledge import bot_id


def test_diagnostics_returns_bounded_active_issues_and_full_counts(setup):
    client, app = setup
    h = auth(client)
    bot = bot_id(client, h)
    with app.state.sessions.begin() as db:
        for i in range(26):
            doc = Document(
                assistant_id=bot,
                title=f"source {i}",
                content_hash=f"diagnostics-{i}",
                content=b"private source",
                kind="txt",
                status="failed" if i < 25 else "ready",
                error="Indexing warning",
                created_at=i,
            )
            db.add(doc)
            db.flush()
            if i == 0:
                db.add(ArchivedDocument(document_id=doc.id))
    response = client.get(f"/v1/assistants/{bot}/diagnostics", headers=h)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["documents"] == {"ready": 1, "queued": 0, "failed": 24}
    assert data["issues_total"] == 25
    assert len(data["issues"]) == 20
    assert data["issues"][0]["title"] == "source 25"
    assert "private source" not in response.text
