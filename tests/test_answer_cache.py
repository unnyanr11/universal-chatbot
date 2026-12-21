"""Same-user, source-version-bound answer reuse without a new cache database."""

from platform_api.answer_cache import AnswerCache
from platform_api.database import AnswerFeedback, AssistantUsage
from test_foundation import auth
from test_integrations import enable, guest, publish
from test_knowledge import bot_id, upload_ready


class Provider:
    def __init__(self):
        self.calls = 0

    async def complete(self, prompt):
        self.calls += 1
        return f"Warranty lasts twelve months [1]. Request {self.calls}."


def ask(client, root, headers, **changes):
    response = client.post(
        root + "/chat",
        headers=headers,
        json={"text": "How long is the warranty?", "mode": "auto", **changes},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_cache_reuses_only_same_user_exact_first_turn_and_skips_generation_budget(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.")
    publish(client, owner, assistant)
    enable(client, owner, assistant)
    visitor, other = guest(client, assistant), guest(client, assistant)
    provider = app.state.provider = Provider()
    first = ask(client, root, visitor)
    repeat = ask(client, root, visitor)
    assert first["mode"] == "model" and repeat["mode"] == "cached"
    assert repeat["text"] == first["text"] and repeat["citations"] == first["citations"]
    assert repeat["message_id"] != first["message_id"]
    assert repeat["conversation_id"] != first["conversation_id"]
    assert ask(client, root, other)["mode"] == "model"
    assert ask(client, root, visitor, text="How long does the warranty last?")["mode"] == "model"
    assert ask(client, root, visitor, conversation_id=first["conversation_id"])["mode"] == "model"
    assert provider.calls == 4
    with app.state.sessions() as db:
        assert db.get(AssistantUsage, assistant).total_attempts == 4
    # Reuse still works when AI generation is paused; explicit mode is blocked.
    client.put(root + "/usage", headers=owner, json={"daily_limit": 0, "revision": 0})
    assert ask(client, root, visitor)["mode"] == "cached"
    assert ask(client, root, visitor, text="What warranty applies?")["mode"] == "extractive"
    explicit = client.post(
        root + "/chat",
        headers=visitor,
        json={"text": "How long is the warranty?", "mode": "model"},
    )
    assert explicit.status_code == 429
    assert provider.calls == 4


def test_invalidation_deletion_feedback_publication_provider_and_opt_out(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    doc = upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.")
    publish(client, owner, assistant)
    app.state.provider = Provider()

    original = ask(client, root, owner)
    assert ask(client, root, owner)["mode"] == "cached"
    assert (
        client.delete(
            root + "/conversations/" + original["conversation_id"], headers=owner
        ).status_code
        == 204
    )
    fresh = ask(client, root, owner)
    assert fresh["mode"] == "model"
    with app.state.sessions.begin() as db:
        db.add(AnswerFeedback(message_id=fresh["message_id"], helpful=False))
    assert ask(client, root, owner)["mode"] == "model"
    assert ask(client, root, owner)["mode"] == "cached"
    publish(client, owner, assistant, tone="formal")
    assert ask(client, root, owner)["mode"] == "model"
    assert ask(client, root, owner)["mode"] == "cached"
    app.state.provider = Provider()
    assert ask(client, root, owner)["mode"] == "model"
    publish(client, owner, assistant, reuse_answers=False)
    assert ask(client, root, owner)["mode"] == "model"
    assert ask(client, root, owner)["mode"] == "model"
    publish(client, owner, assistant, reuse_answers=True)
    assert ask(client, root, owner)["mode"] == "model"
    assert ask(client, root, owner)["mode"] == "cached"
    assert client.delete(root + "/documents/" + doc, headers=owner).status_code == 204
    result = ask(client, root, owner)
    assert result["mode"] == "extractive" and not result["citations"]


def test_draft_preview_personal_preferences_and_invalid_model_output_do_not_cache(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.")
    provider = app.state.provider = Provider()
    assert ask(client, root, owner)["mode"] == "model"
    assert ask(client, root, owner)["mode"] == "model"
    publish(client, owner, assistant)
    preview = client.post(root + "/preview", headers=owner).json()
    private = {"Authorization": "Bearer " + preview["access_token"]}
    assert ask(client, root, private)["mode"] == "model"
    assert ask(client, root, private)["mode"] == "model"
    assert (
        client.post(
            "/v1/projects/cedar/memories",
            headers=owner,
            json={"text": "Use concise replies", "consent": True},
        ).status_code
        == 201
    )
    assert ask(client, root, owner)["mode"] == "model"
    assert ask(client, root, owner)["mode"] == "model"
    assert provider.calls == 6

    class Invalid:
        async def complete(self, prompt):
            return "Unsupported [99]."

    app.state.provider = Invalid()
    enable(client, owner, assistant)
    visitor = guest(client, assistant)
    assert ask(client, root, visitor)["mode"] == "extractive"
    assert ask(client, root, visitor)["mode"] == "extractive"


def test_lru_expiration_is_bounded_and_non_sliding():
    now = [0]
    cache = AnswerCache(capacity=2, ttl=10, clock=lambda: now[0])
    cache.remember(b"a", "one")
    cache.remember(b"b", "two")
    assert cache.get(b"a") == "one"
    cache.remember(b"c", "three")
    assert cache.get(b"b") is None
    now[0] = 9
    assert cache.get(b"a") == "one"
    now[0] = 10
    assert cache.get(b"a") is None and cache.get(b"c") is None
