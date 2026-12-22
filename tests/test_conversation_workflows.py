import time

from platform_api.database import ConversationWorkflow
from platform_api.worker import run_once
from test_foundation import auth
from test_integrations import enable, guest, publish
from test_knowledge import bot_id

PROJECT = "/v1/projects/cedar"


def create_route(client, h):
    body = {
        "name": "Visitor routing",
        "nodes": [
            {
                "type": "message",
                "key": "welcome",
                "arguments": {"value": "Welcome to the request flow."},
            },
            {
                "type": "collect",
                "key": "urgent",
                "label": "Is your request urgent?",
                "value_type": "boolean",
            },
            {"type": "branch", "key": "urgent", "equals": True, "target": 3, "else_target": 4},
            {
                "type": "message",
                "key": "reply",
                "arguments": {"value": "High priority request."},
                "next_target": 5,
            },
            {"type": "message", "key": "reply", "arguments": {"value": "Standard request."}},
            {"type": "end"},
        ],
    }
    created = client.post(PROJECT + "/workflows", headers=h, json=body)
    assert created.status_code == 201, created.text
    return {"phrase": "Get support", "workflow_id": created.json()["id"], "version": 1}


def chat(client, root, headers, text, conversation=None):
    data = {"text": text}
    if conversation:
        data["conversation_id"] = conversation
    result = client.post(root + "/chat", headers=headers, json=data)
    assert result.status_code == 200, result.text
    return result.json()


def test_public_workflow_routing_and_private_state(setup):
    client, app = setup
    h = auth(client)
    root = "/v1/assistants/" + bot_id(client, h)
    assistant = root.rsplit("/", 1)[1]
    trigger = create_route(client, h)
    publish(client, h, assistant, workflow_triggers=[trigger])
    enable(client, h, assistant)
    visitor, other = guest(client, assistant), guest(client, assistant)
    assert chat(client, root, visitor, "How to get support please")["mode"] != "workflow"
    started = chat(client, root, visitor, "GET   SUPPORT")
    assert started["mode"] == "workflow" and "Is your request urgent?" in started["text"]
    conversation = started["conversation_id"]
    with app.state.sessions() as db:
        assert db.get(ConversationWorkflow, conversation) is not None
    denied = client.post(
        root + "/chat", headers=other, json={"text": "yes", "conversation_id": conversation}
    )
    assert denied.status_code == 404
    invalid = chat(client, root, visitor, "perhaps", conversation)
    assert "reply yes or no" in invalid["text"]
    finished = chat(client, root, visitor, "yes", conversation)
    assert finished["text"] == "High priority request."
    assert chat(client, root, visitor, "ordinary question", conversation)["mode"] != "workflow"
    with app.state.sessions() as db:
        assert db.get(ConversationWorkflow, conversation) is None
    second = chat(client, root, visitor, "Get support", conversation)
    assert second["mode"] == "workflow"
    assert chat(client, root, visitor, "no", conversation)["text"] == "Standard request."
    chat(client, root, visitor, "Get support", conversation)
    assert "cancelled" in chat(client, root, visitor, "/cancel", conversation)["text"]
    chat(client, root, visitor, "Get support", conversation)
    assert (
        client.delete(root + "/conversations/" + conversation, headers=visitor).status_code == 204
    )
    with app.state.sessions() as db:
        assert db.get(ConversationWorkflow, conversation) is None


def test_draft_preview_version_pinning_and_cancellation_on_republish(setup):
    client, app = setup
    h = auth(client)
    assistant = bot_id(client, h)
    root = "/v1/assistants/" + assistant
    trigger = create_route(client, h)
    publish(client, h, assistant)
    enable(client, h, assistant)
    visitor = guest(client, assistant)
    current = client.get(root + "/configuration", headers=h).json()
    current["configuration"]["workflow_triggers"] = [trigger]
    change = client.put(
        root + "/configuration",
        headers=h,
        json={"revision": current["revision"], "configuration": current["configuration"]},
    )
    assert change.status_code == 200
    assert chat(client, root, visitor, "Get support")["mode"] != "workflow"
    token = client.post(root + "/preview", headers=h).json()["access_token"]
    preview = {"Authorization": "Bearer " + token}
    assert chat(client, root, preview, "Get support")["mode"] == "workflow"
    assert (
        client.post(
            root + "/publish", headers=h, json={"revision": change.json()["revision"]}
        ).status_code
        == 200
    )
    started = chat(client, root, visitor, "Get support")
    conversation = started["conversation_id"]
    # New workflow version alone cannot alter the pinned public definition.
    new = client.post(
        PROJECT + "/workflows/" + trigger["workflow_id"] + "/versions",
        headers=h,
        json={"name": "New version", "nodes": [{"type": "end"}]},
    )
    assert new.status_code == 201
    assert chat(client, root, visitor, "no", conversation)["text"] == "Standard request."
    chat(client, root, visitor, "Get support", conversation)
    publish(client, h, assistant, workflow_triggers=[])
    assert "expired or changed" in chat(client, root, visitor, "yes", conversation)["text"]
    with app.state.sessions() as db:
        assert db.get(ConversationWorkflow, conversation) is None


def test_unsafe_trigger_rejected_expiry_and_handoff(setup):
    client, app = setup
    h = auth(client)
    assistant = bot_id(client, h)
    root = "/v1/assistants/" + assistant
    trigger = create_route(client, h)
    config = client.get(root + "/configuration", headers=h).json()

    def save(triggers):
        return client.put(
            root + "/configuration",
            headers=h,
            json={
                "revision": config["revision"],
                "configuration": {**config["configuration"], "workflow_triggers": triggers},
            },
        )

    assert save([trigger, {**trigger, "phrase": "GET  support"}]).status_code == 422
    assert save([{**trigger, "workflow_id": "unknown"}]).status_code == 422
    booking = client.post(
        PROJECT + "/workflows",
        headers=h,
        json={"name": "Services", "nodes": [{"type": "services"}, {"type": "end"}]},
    )
    assert booking.status_code == 201
    assert save([{**trigger, "workflow_id": booking.json()["id"]}]).status_code == 422
    publish(client, h, assistant, workflow_triggers=[trigger])
    enable(client, h, assistant)
    visitor = guest(client, assistant)
    conversation = chat(client, root, visitor, "Get support")["conversation_id"]
    with app.state.sessions.begin() as db:
        db.get(ConversationWorkflow, conversation).expires_at = int(time.time()) - 1
    run_once(app.state.sessions)
    with app.state.sessions() as db:
        assert db.get(ConversationWorkflow, conversation) is None
    chat(client, root, visitor, "Get support", conversation)
    ticket = client.post(
        PROJECT + "/tickets",
        headers=visitor,
        json={"conversation_id": conversation, "subject": "Human please"},
    )
    assert ticket.status_code == 201, ticket.text
    with app.state.sessions() as db:
        assert db.get(ConversationWorkflow, conversation) is None
    assert chat(client, root, visitor, "yes", conversation)["mode"] == "handoff"
