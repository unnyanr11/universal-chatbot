"""Generation budgets are atomic, scoped, and never count free source answers."""

from concurrent.futures import ThreadPoolExecutor

from platform_api.database import AssistantUsage, Membership, PublicWorkspace
from platform_api.inference import ProviderUnavailable
from platform_api.usage import reserve
from test_foundation import auth
from test_knowledge import bot_id, upload_ready


def test_budget_counts_model_and_tests_but_not_source_mode(setup, monkeypatch):
    client, app = setup
    headers = auth(client)
    assistant = bot_id(client, headers)
    upload_ready(client, app, headers, assistant, "Warranty lasts twelve months.")
    root = f"/v1/assistants/{assistant}"
    calls = []

    class Provider:
        async def complete(self, prompt):
            calls.append(prompt)
            return "Warranty is twelve months [1]."

    app.state.provider = Provider()
    assert client.get(root + "/usage", headers=headers).json()["daily_limit"] == 1000
    assert (
        client.put(
            root + "/usage", headers=headers, json={"daily_limit": 2, "revision": 0}
        ).status_code
        == 200
    )
    assert client.post(root + "/provider/test", headers=headers).status_code == 200
    assert (
        client.post(
            root + "/chat", headers=headers, json={"text": "warranty", "mode": "model"}
        ).status_code
        == 200
    )
    rejected = client.post(root + "/provider/test", headers=headers)
    assert rejected.status_code == 429
    assert rejected.json()["error"]["code"] == "AI_DAILY_LIMIT_REACHED"
    auto = client.post(root + "/chat", headers=headers, json={"text": "warranty", "mode": "auto"})
    assert auto.json()["mode"] == "extractive"
    streamed = client.post(
        root + "/chat",
        headers={**headers, "Accept": "text/event-stream"},
        json={"text": "warranty", "mode": "model"},
    )
    assert "AI_DAILY_LIMIT_REACHED" in streamed.text and "event: token" not in streamed.text
    assert len(calls) == 2
    assert client.get(root + "/usage", headers=headers).json()["attempts_today"] == 2

    assert (
        client.put(
            root + "/usage", headers=headers, json={"daily_limit": 4, "revision": 0}
        ).status_code
        == 409
    )
    updated = client.put(
        root + "/usage", headers=headers, json={"daily_limit": 3, "revision": 1}
    ).json()
    assert updated["remaining_today"] == 1
    assert updated["total_attempts"] == 2

    class Failure:
        async def complete(self, prompt):
            raise ProviderUnavailable()

    app.state.provider = Failure()
    assert client.post(root + "/provider/test", headers=headers).status_code == 503
    assert client.get(root + "/usage", headers=headers).json()["attempts_today"] == 3
    day = updated["reset_at"] // 86400
    monkeypatch.setattr("platform_api.usage.utc_day", lambda: day)
    reset = client.get(root + "/usage", headers=headers).json()
    assert reset["attempts_today"] == 0 and reset["total_attempts"] == 3
    reserve(app.state.sessions, assistant)
    assert client.get(root + "/usage", headers=headers).json()["total_attempts"] == 4


def test_concurrent_budget_and_workspace_boundaries(setup, monkeypatch):
    client, app = setup
    headers = auth(client)
    assistant = bot_id(client, headers)
    root = f"/v1/assistants/{assistant}/usage"
    assert (
        client.put(root, headers=headers, json={"daily_limit": 3, "revision": 0}).status_code == 200
    )

    def attempt(_):
        try:
            reserve(app.state.sessions, assistant)
            return True
        except ProviderUnavailable as exc:
            assert exc.code == "AI_DAILY_LIMIT_REACHED"
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(attempt, range(16))) == 3
    assert client.get(root, headers=headers).json()["attempts_today"] == 3
    assert client.get(root, headers=auth(client, "harbor")).status_code == 404
    with app.state.sessions.begin() as db:
        db.get(Membership, ("cedar", "cedar")).role = "developer"
    assert (
        client.put(root, headers=headers, json={"daily_limit": 100, "revision": 1}).status_code
        == 403
    )
    with app.state.sessions.begin() as db:
        db.get(Membership, ("cedar", "cedar")).role = "owner"
    assert (
        client.put(root, headers=headers, json={"daily_limit": 0, "revision": 1}).status_code == 200
    )
    assert not attempt(None)
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
    assert client.get(root, headers=headers).status_code == 403
    assert (
        client.put(root, headers=headers, json={"daily_limit": 100, "revision": 2}).status_code
        == 403
    )
    monkeypatch.setenv("PLATFORM_MODE", "control-plane")
    assert client.get(root, headers=headers).status_code == 403
    with app.state.sessions() as db:
        assert db.get(AssistantUsage, assistant).total_attempts == 3
