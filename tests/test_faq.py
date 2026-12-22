"""FAQ fast path protects publication scope and avoids unnecessary inference."""

from platform_api.faq import exact_faq, normalize_question
from test_foundation import auth
from test_integrations import publish
from test_knowledge import bot_id, upload_ready


def test_normalization_preserves_meaningful_punctuation():
    assert normalize_question("  What IS C++? ") == normalize_question("what is c++")
    assert normalize_question("What is C++?") != normalize_question("What is C?")
    assert normalize_question("Version 1.5?") != normalize_question("Version 15?")


def test_faq_bypasses_search_and_detects_conflict(setup, monkeypatch):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(
        client,
        app,
        owner,
        assistant,
        "Question: What is the warranty?\nAnswer: Twelve months.",
        "FAQ - warranty.txt",
    )
    publish(client, owner, assistant)

    def unexpected(*args, **kwargs):
        raise AssertionError("Exact FAQs must never call search or inference")

    monkeypatch.setattr("platform_api.knowledge.retrieve", unexpected)
    monkeypatch.setattr("platform_api.semantic.semantic_retrieve", unexpected)
    monkeypatch.setattr("platform_api.providers.resolve_provider", unexpected)

    def ask():
        response = client.post(
            root + "/chat",
            headers=owner,
            json={"text": "what is the warranty", "mode": "auto", "retrieval": "hybrid"},
        )
        assert response.status_code == 200, response.text
        return response.json()

    first = ask()
    assert first["mode"] == "faq"
    assert first["text"] == "[1] Twelve months."
    assert len(first["citations"]) == 1
    upload_ready(
        client,
        app,
        owner,
        assistant,
        "Question: What is the warranty?\nAnswer: Six months.",
        "FAQ - changed warranty.txt",
    )
    # Unpublished information must not alter the live answer.
    assert ask()["text"] == first["text"]
    with app.state.sessions() as db:
        assert exact_faq(db, assistant, "What is the warranty?", preview=True)[2] == "faq_conflict"
    publish(client, owner, assistant)
    result = ask()
    assert result["mode"] == "faq_conflict"
    assert len(result["citations"]) == 2
    assert "clarify" in result["text"]
    assert client.get(root + "/usage", headers=owner).json()["total_attempts"] == 0


def test_incomplete_unrelated_and_wrong_scope_do_not_shortcut(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    unrelated = bot_id(client, auth(client, "harbor"), "harbor")
    upload_ready(
        client,
        app,
        owner,
        assistant,
        "Question: What is the warranty?\nAnswer: " + "long " * 400,
        "FAQ - long.txt",
    )
    upload_ready(
        client,
        app,
        owner,
        assistant,
        "Question: How many seats?\nAnswer: Four.",
        "notes.txt",
    )
    upload_ready(
        client,
        app,
        owner,
        assistant,
        "Question: What is the location?\nAnswer: Main office.",
        "FAQ - location.txt",
    )
    with app.state.sessions() as db:
        assert exact_faq(db, assistant, "What is the location?")[2] == "faq"
        assert exact_faq(db, unrelated, "What is the location?") is None
        assert exact_faq(db, assistant, "What is the warranty?") is None
        assert exact_faq(db, assistant, "How many seats?") is None
        assert exact_faq(db, unrelated, "What is the warranty?") is None
