import time

from platform_api.database import Chunk, ChunkLexical, ChunkTerm, Document, WebsiteWatch
from platform_api.inference import ProviderUnavailable
from platform_api.lexical import backfill_once
from platform_api.semantic import diverse_passages
from platform_api.website_sync import check_once
from platform_api.worker import run_once
from sqlalchemy import delete, func, select
from test_foundation import auth
from test_integrations import enable, guest, publish
from test_knowledge import bot_id, upload_ready


def test_inverted_index_matches_legacy_and_cascades(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    document = upload_ready(client, app, owner, assistant, "Bicycle repairs every Tuesday.")
    upload_ready(client, app, owner, assistant, "Bicycle rentals are available.", "rentals.txt")
    indexed = client.get(root + "/search?q=bicycle+repairs", headers=owner).json()
    assert indexed["items"][0]["document_id"] == document
    with app.state.sessions.begin() as db:
        assert db.scalar(select(func.count()).select_from(ChunkTerm)) > 0
        db.execute(delete(ChunkTerm))
        db.execute(delete(ChunkLexical))
    assert client.get(root + "/search?q=bicycle+repairs", headers=owner).json() == indexed
    assert backfill_once(app.state.sessions)
    assert not backfill_once(app.state.sessions)
    assert client.get(root + "/search?q=bicycle+repairs", headers=owner).json() == indexed
    with app.state.sessions() as db:
        chunk = db.scalar(select(Chunk.id).where(Chunk.document_id == document))
    assert client.delete(root + "/documents/" + document, headers=owner).status_code == 204
    with app.state.sessions() as db:
        assert not db.get(ChunkLexical, chunk)
        assert not db.scalar(select(ChunkTerm).where(ChunkTerm.chunk_id == chunk))


def test_website_change_review_and_publication(setup, monkeypatch):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    page = {
        "url": "https://business.example/hours",
        "title": "Hours",
        "text": "Opening hours: nine.",
        "color": "#123456",
        "font_family": "georgia",
    }
    monkeypatch.setattr("platform_api.integrations.read_page", lambda url: page.copy())
    monkeypatch.setattr("platform_api.website_sync.read_page", lambda url: page.copy())
    review = client.post(root + "/website-review", headers=owner, json={"url": page["url"]}).json()
    response = client.post(
        root + "/website-import", headers=owner, json={"review_id": review["id"], "accepted": True}
    )
    assert response.status_code == 202, response.text
    original = response.json()["id"]
    assert run_once(app.state.sessions)
    watch = client.get(root + "/documents", headers=owner).json()["items"][0]["website"]
    path = root + "/website-watches/" + watch["id"]
    publish(client, owner, assistant)
    enable(client, owner, assistant)
    visitor = guest(client, assistant)
    assert client.get(path, headers=visitor).status_code == 403
    assert client.put(path, headers=owner, json={"interval_hours": 24}).status_code == 200
    assert check_once(app.state.sessions)
    assert client.get(path, headers=owner).json()["state"] == "unchanged"
    assert not check_once(app.state.sessions)
    page["text"] = "Opening hours: eleven."
    with app.state.sessions.begin() as db:
        db.get(WebsiteWatch, watch["id"]).next_check = int(time.time()) - 1
    assert check_once(app.state.sessions)
    pending = client.get(path, headers=owner).json()
    assert pending["pending_text"] == page["text"]
    assert (
        client.post(
            path + "/review", headers=owner, json={"accepted": True, "pending_hash": "0" * 64}
        ).status_code
        == 409
    )
    assert (
        "nine"
        in client.post(root + "/chat", headers=visitor, json={"text": "Opening hours"}).json()[
            "text"
        ]
    )
    response = client.post(
        path + "/review",
        headers=owner,
        json={"accepted": True, "pending_hash": pending["pending_hash"]},
    )
    assert response.status_code == 202, response.text
    replacement = response.json()["replacement_id"]
    assert run_once(app.state.sessions)
    docs = {d["id"]: d for d in client.get(root + "/documents", headers=owner).json()["items"]}
    assert docs[original]["status"] == "archived"
    assert docs[replacement]["status"] == "ready"
    assert docs[replacement]["website"]["id"] == watch["id"]
    assert (
        "nine"
        in client.post(root + "/chat", headers=visitor, json={"text": "Opening hours"}).json()[
            "text"
        ]
    )
    # Draft tests see the new source while the old publication still serves visitors.
    result = client.post(
        root + "/evaluate",
        headers=owner,
        json={"cases": [{"question": "Opening hours", "expected": "eleven"}]},
    )
    assert result.json()["passed"] == 1
    publish(client, owner, assistant)
    assert (
        "eleven"
        in client.post(root + "/chat", headers=visitor, json={"text": "Opening hours"}).json()[
            "text"
        ]
    )
    with app.state.sessions() as db:
        assert db.get(Document, original).status == "ready"


def test_automatic_answer_routing(setup, monkeypatch):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(
        client,
        app,
        owner,
        assistant,
        "Question: What are the opening hours?\nAnswer: Nine to five.",
        "FAQ - hours.txt",
    )
    calls = []

    def unavailable(*args):
        calls.append(True)
        raise ProviderUnavailable()

    monkeypatch.setattr("platform_api.providers.resolve_provider", unavailable)
    result = client.post(
        root + "/chat", headers=owner, json={"text": "What are the opening hours?", "mode": "auto"}
    )
    assert result.status_code == 200, result.text
    assert result.json()["mode"] == "faq"
    assert result.json()["text"] == "[1] Nine to five."
    assert not calls
    assert client.get(root + "/usage", headers=owner).json()["total_attempts"] == 0
    result = client.post(
        root + "/chat", headers=owner, json={"text": "Opening hours", "mode": "auto"}
    )
    assert result.status_code == 200
    assert result.json()["mode"] == "extractive"
    assert "Nine to five" in result.json()["text"]
    assert calls == [True]
    result = client.post(
        root + "/chat", headers=owner, json={"text": "Opening hours", "mode": "model"}
    )
    assert result.status_code == 503


def test_reranker_suppresses_duplicate_evidence():
    ranked = [
        {"text": "Office opens every Monday at nine", "chunk_id": "1"},
        {"text": "Office opens every Monday at nine.", "chunk_id": "2"},
        {"text": "Refund policy is thirty days", "chunk_id": "3"},
    ]
    assert [p["chunk_id"] for p in diverse_passages(ranked)] == ["1", "3"]
