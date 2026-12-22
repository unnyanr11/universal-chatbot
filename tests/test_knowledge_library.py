"""Visual labels, safe draft selection and staged incremental source revisions."""

from platform_api.database import Document, DocumentOrganization, Job
from platform_api.worker import run_once
from sqlalchemy import func, select
from test_foundation import auth
from test_integrations import publish
from test_knowledge import bot_id, upload_ready


def test_labels_and_selection_preserve_published_snapshot(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    doc = upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.", "policy.txt")
    publish(client, owner, assistant)
    original = client.get(root + "/documents", headers=owner).json()["items"][0]
    assert original["published"] and original["draft_included"]
    payload = {"revision": 0, "category": "Policies", "tags": ["warranty", "returns", "warranty"]}
    response = client.put(root + f"/documents/{doc}/organization", headers=owner, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["tags"] == ["warranty", "returns"]
    assert (
        client.put(root + f"/documents/{doc}/organization", headers=owner, json=payload).status_code
        == 409
    )
    assert (
        client.post(
            root + "/documents/draft-selection",
            headers=owner,
            json={"document_ids": [doc, "unrelated"], "included": False},
        ).status_code
        == 404
    )
    assert (
        client.post(
            root + "/documents/draft-selection",
            headers=owner,
            json={"document_ids": [doc], "included": False},
        ).status_code
        == 200
    )
    assert (
        client.post(
            root + "/documents/draft-selection",
            headers=owner,
            json={"document_ids": [doc], "included": False},
        ).status_code
        == 200
    )
    item = client.get(root + "/documents", headers=owner).json()["items"][0]
    assert item["status"] == "archived" and item["published"] and not item["draft_included"]
    assert client.get(root + "/search?q=warranty", headers=owner).json()["items"]
    publish(client, owner, assistant)
    assert not client.get(root + "/search?q=warranty", headers=owner).json()["items"]
    assert (
        client.post(
            root + "/documents/draft-selection",
            headers=owner,
            json={"document_ids": [doc], "included": True},
        ).status_code
        == 200
    )
    publish(client, owner, assistant)
    assert client.get(root + "/search?q=warranty", headers=owner).json()["items"]
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 1
    assert (
        client.get(root + f"/documents/{doc}/edit", headers=auth(client, "harbor")).status_code
        == 404
    )


def test_staged_text_revision_does_not_mutate_live_source(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    doc = upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.", "policy.txt")
    publish(client, owner, assistant)
    route = root + f"/documents/{doc}"
    editor = client.get(route + "/edit", headers=owner).json()
    unchanged = client.post(
        route + "/revisions",
        headers=owner,
        json={"expected_hash": editor["hash"], "content": editor["content"]},
    )
    assert unchanged.status_code == 202 and unchanged.json()["unchanged"]
    staged = client.post(
        route + "/revisions",
        headers=owner,
        json={"expected_hash": editor["hash"], "content": "Warranty lasts six months."},
    )
    assert staged.status_code == 202, staged.text
    replacement = staged.json()["id"]
    assert replacement != doc
    assert (
        client.post(root + f"/documents/{replacement}/activate-revision", headers=owner).status_code
        == 409
    )
    assert run_once(app.state.sessions)
    docs = {d["id"]: d for d in client.get(root + "/documents", headers=owner).json()["items"]}
    assert docs[replacement]["status"] == "archived"
    assert docs[replacement]["processing_status"] == "ready"
    assert docs[doc]["draft_included"]
    assert (
        client.post(
            root + "/documents/draft-selection",
            headers=owner,
            json={"document_ids": [replacement], "included": True},
        ).status_code
        == 409
    )
    # Repeated edit attempts cannot queue duplicate revisions.
    assert (
        client.post(
            route + "/revisions",
            headers=owner,
            json={"expected_hash": editor["hash"], "content": "Warranty lasts three months."},
        ).status_code
        == 409
    )
    assert (
        client.post(root + f"/documents/{replacement}/activate-revision", headers=owner).status_code
        == 200
    )
    assert (
        "twelve months"
        in client.get(root + "/search?q=warranty", headers=owner).json()["items"][0]["text"]
    )
    publish(client, owner, assistant)
    assert (
        "six months"
        in client.get(root + "/search?q=warranty", headers=owner).json()["items"][0]["text"]
    )
    with app.state.sessions() as db:
        assert db.get(Document, doc).content == b"Warranty lasts twelve months."
        assert db.get(DocumentOrganization, replacement).replaces_document_id == doc
        assert db.scalar(select(func.count()).select_from(Job)) == 2
