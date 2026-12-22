"""Consent, report boundaries, aggregation, feedback and retention."""

import time

from platform_api.database import KnowledgeGapSample, Membership, PublicWorkspace
from platform_api.worker import run_once
from sqlalchemy import func, select
from test_foundation import auth
from test_integrations import enable, guest, publish
from test_knowledge import bot_id, upload_ready


def test_gap_reports_consent_scope_and_deletion(setup, monkeypatch):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "The warranty lasts twelve months.")
    publish(client, owner, assistant)
    enable(client, owner, assistant)
    visitor = guest(client, assistant)

    def ask(headers, text, share=False, conversation=None):
        res = client.post(
            root + "/chat",
            headers=headers,
            json={
                "text": text,
                "mode": "extractive",
                "share_for_improvement": share,
                "conversation_id": conversation,
            },
        )
        assert res.status_code == 200, res.text
        return res.json()

    def report():
        res = client.get(root + "/knowledge-gaps", headers=owner)
        assert res.status_code == 200, res.text
        return res.json()

    ask(visitor, "What is the moon orbit time?")
    ask(visitor, "Contact person@example.com", True)
    ask(visitor, "My contact number is 1234567890", True)
    ask(owner, "Private owner question", True)
    preview = client.post(root + "/preview", headers=owner).json()["access_token"]
    ask({"Authorization": "Bearer " + preview}, "Private preview question", True)
    assert report()["items"] == []

    first = ask(visitor, "What is the delivery fee?", True)
    ask(visitor, "what is the delivery fee", True)
    supported = ask(visitor, "How long is the warranty?", True)
    assert report()["items"] == [
        {
            "question": report()["items"][0]["question"],
            "occurrences": 2,
            "no_sources": 2,
            "faq_conflict": 0,
            "not_helpful": 0,
        }
    ]
    assert report()["items"][0]["question"].lower().rstrip("?") == "what is the delivery fee"

    def rate(helpful):
        response = client.post(
            root + "/feedback",
            headers=visitor,
            json={"message_id": supported["message_id"], "helpful": helpful},
        )
        assert response.status_code == 200, response.text

    rate(False)
    assert report()["items"][1]["not_helpful"] == 1
    rate(True)
    assert len(report()["items"]) == 1
    assert client.get(root + "/knowledge-gaps", headers=visitor).status_code == 403
    assert client.get(root + "/knowledge-gaps", headers=auth(client, "harbor")).status_code == 404
    with app.state.sessions.begin() as db:
        db.add(Membership(user_id="harbor", organization_id="cedar", role="developer"))
    assert client.get(root + "/knowledge-gaps", headers=auth(client, "harbor")).status_code == 403

    response = client.delete(root + "/conversations/" + first["conversation_id"], headers=visitor)
    assert response.status_code == 204, response.text
    assert report()["items"][0]["occurrences"] == 1
    with app.state.sessions.begin() as db:
        for sample in db.scalars(select(KnowledgeGapSample)):
            sample.expires_at = int(time.time()) - 1
    assert report()["items"] == []
    run_once(app.state.sessions)
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(KnowledgeGapSample)) == 0
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
    monkeypatch.delenv("PUBLIC_WORKSPACE_RUNTIME", raising=False)
    assert client.get(root + "/knowledge-gaps", headers=owner).status_code == 403


def test_conflicting_faq_report_without_generation(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    for hours in ("9 AM", "10 AM"):
        upload_ready(
            client,
            app,
            owner,
            assistant,
            f"Question: When do you open?\nAnswer: {hours}.",
            f"FAQ - {hours}.txt",
        )
    publish(client, owner, assistant)
    enable(client, owner, assistant)
    visitor = guest(client, assistant)
    response = client.post(
        root + "/chat",
        headers=visitor,
        json={"text": "When do you open?", "mode": "auto", "share_for_improvement": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "faq_conflict"
    item = client.get(root + "/knowledge-gaps", headers=owner).json()["items"][0]
    assert item["faq_conflict"] == 1 and item["no_sources"] == 0
    assert client.get(root + "/usage", headers=owner).json()["total_attempts"] == 0
