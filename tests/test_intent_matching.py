from platform_api.intent_matching import match_trigger
from test_conversation_workflows import chat, create_route
from test_foundation import auth
from test_integrations import enable, guest, publish
from test_knowledge import bot_id


def test_local_matching_is_opt_in_exact_first_and_conservative():
    support = {
        "phrase": "Get support",
        "aliases": ["assistance", "technical help"],
        "matching": "intent",
        "workflow_id": "support",
        "version": 1,
    }
    sales = {
        "phrase": "Sales",
        "aliases": ["price"],
        "matching": "exact",
        "workflow_id": "sales",
        "version": 1,
    }
    assert match_trigger([support, sales], "I need assistance!") == support
    assert match_trigger([support, sales], "Could you please get support?") == support
    assert match_trigger([support, sales], "Price") == sales
    assert match_trigger([support, sales], "Could you please show me price?") is None
    for text in (
        "I do not need assistance",
        "I need assistance with my invoice",
        "support or sales",
        "don't get support",
        "/cancel",
    ):
        assert match_trigger([support, sales], text) is None
    competing = {**sales, "phrase": "Please get support", "matching": "intent"}
    assert match_trigger([support, competing], "Please get support") == competing
    assert match_trigger([support, competing], "Could you get support?") is None


def test_trigger_picker_and_preview_then_published_flexible_route(setup):
    client, _ = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = "/v1/assistants/" + assistant
    trigger = {**create_route(client, owner), "matching": "intent", "aliases": ["assistance"]}
    choices = client.get("/v1/projects/cedar/workflow-choices", headers=owner)
    assert choices.status_code == 200, choices.text
    assert choices.json()["items"] == [
        {"id": trigger["workflow_id"], "number": 1, "name": "Visitor routing"}
    ]
    result = client.post(
        "/v1/projects/cedar/workflow-trigger-test",
        headers=owner,
        json={"text": "I need assistance", "triggers": [trigger]},
    )
    assert result.status_code == 200 and result.json()["matched"]["phrase"] == "Get support"
    publish(client, owner, assistant, workflow_triggers=[trigger])
    enable(client, owner, assistant)
    visitor = guest(client, assistant)
    assert chat(client, root, visitor, "I don't need assistance")["mode"] != "workflow"
    assert chat(client, root, visitor, "I need assistance")["mode"] == "workflow"
    # Publication stamp is read every turn: a warm cache cannot keep old triggers active.
    publish(client, owner, assistant, workflow_triggers=[])
    assert chat(client, root, visitor, "I need assistance")["mode"] != "workflow"
