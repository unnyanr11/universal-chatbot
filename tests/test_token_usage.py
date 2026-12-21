"""Reported-token metering, flat-rate math and runtime-only enforcement."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
from platform_api.cloud import CloudProvider
from platform_api.database import AssistantTokenUsage, Membership, PublicWorkspace
from platform_api.token_report import Capture, cloud_usage, current, local_usage, report
from platform_api.token_usage import record, utc_day
from test_foundation import auth
from test_knowledge import bot_id, upload_ready


def get_slots(client, headers, root):
    result = client.get(root + "/token-usage", headers=headers)
    assert result.status_code == 200, result.text
    return result.json()["items"]


def test_usage_meter_rates_stream_and_model_change(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.")
    missing = False

    def handler(request):
        body = json.loads(request.content)
        if body["stream"]:
            assert body["stream_options"] == {"include_usage": True}
            events = [
                {"choices": [{"delta": {"content": "Warranty lasts twelve months [1]."}}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 20}},
            ]
            return httpx.Response(
                200,
                text="".join("data: " + json.dumps(e) + "\n\n" for e in events)
                + "data: [DONE]\n\n",
                headers={"content-type": "text/event-stream"},
            )
        result = {
            "choices": [
                {
                    "message": {"content": "Warranty lasts twelve months [1]."},
                    "finish_reason": "stop",
                }
            ]
        }
        if not missing:
            result["usage"] = {"prompt_tokens": 100, "completion_tokens": 20}
        return httpx.Response(200, json=result)

    app.state.provider = CloudProvider(
        "openai", "account-model", "synthetic-key", transport=httpx.MockTransport(handler)
    )
    item = get_slots(client, owner, root)[0]
    assert item["today"]["estimated_usd"] is None
    rates = {
        "revision": item["revision"],
        "rate_key": item["rate_key"],
        "input_rate": "2.5",
        "output_rate": "10",
    }
    result = client.put(root + "/token-usage/primary", headers=owner, json=rates)
    assert result.status_code == 200, result.text
    assert client.put(root + "/token-usage/primary", headers=owner, json=rates).status_code == 409
    assert client.post(root + "/provider/test", headers=owner).status_code == 200
    response = client.post(
        root + "/chat",
        headers={**owner, "Accept": "text/event-stream"},
        json={"text": "warranty", "mode": "model"},
    )
    assert "event: result" in response.text, response.text
    item = get_slots(client, owner, root)[0]
    assert item["today"] == {
        "input_tokens": 200,
        "output_tokens": 40,
        "reported": 2,
        "unknown": 0,
        "priced": 2,
        "estimated_usd": "0.0009",
    }
    missing = True
    assert client.post(root + "/provider/test", headers=owner).status_code == 200
    assert get_slots(client, owner, root)[0]["today"]["unknown"] == 1
    missing = False
    app.state.provider = CloudProvider(
        "openai", "different-model", "synthetic-key", transport=httpx.MockTransport(handler)
    )
    item = get_slots(client, owner, root)[0]
    assert item["input_rate"] is None and item["output_rate"] is None
    assert client.post(root + "/provider/test", headers=owner).status_code == 200
    item = get_slots(client, owner, root)[0]
    assert item["today"]["reported"] == 3 and item["today"]["priced"] == 2
    assert item["today"]["estimated_usd"] == "0.0009"
    assert client.get(root + "/token-usage", headers=auth(client, "harbor")).status_code == 404


def test_backup_meter_and_missing_provider_report(setup, monkeypatch):
    from cryptography.fernet import Fernet
    from test_routing import ask, setup_connections

    client, app = setup
    monkeypatch.setenv("PROVIDER_SECRET_KEY", Fernet.generate_key().decode())
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "Warranty lasts twelve months.")
    setup_connections(client, owner, root)

    class Provider:
        def __init__(self, name, model, *args, **kw):
            self.name, self.model, self.base_url = name, model, "https://example.invalid"

        async def complete(self, prompt):
            from platform_api.inference import ProviderUnavailable

            if self.model == "primary-model":
                raise ProviderUnavailable(code="PROVIDER_RATE_LIMITED")
            report(50, 15)
            return "Warranty lasts twelve months [1]."

    monkeypatch.setattr("platform_api.providers.CloudProvider", Provider)
    assert ask(client, owner, root).json()["mode"] == "backup"
    primary, backup = get_slots(client, owner, root)
    assert primary["today"]["unknown"] == 1
    assert backup["today"]["reported"] == 1 and backup["today"]["input_tokens"] == 50
    assert backup["today"]["estimated_usd"] is None
    assert client.get(root + "/usage", headers=owner).json()["attempts_today"] == 2
    assert (
        client.post(
            root + "/chat", headers=owner, json={"text": "warranty", "mode": "extractive"}
        ).status_code
        == 200
    )
    assert get_slots(client, owner, root) == [primary, backup]
    with app.state.sessions.begin() as db:
        db.get(Membership, ("cedar", "cedar")).role = "developer"
    assert (
        client.put(
            root + "/token-usage/backup",
            headers=owner,
            json={"revision": 0, "rate_key": backup["rate_key"], "input_rate": 1, "output_rate": 2},
        ).status_code
        == 403
    )
    with app.state.sessions.begin() as db:
        db.add(PublicWorkspace(organization_id="cedar"))
    assert client.get(root + "/token-usage", headers=owner).status_code == 403


def test_atomic_rollover_and_malformed_usage(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    day = utc_day()
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(
            pool.map(
                lambda _: record(app.state.sessions, assistant, "primary", "", (2, 3), day),
                range(16),
            )
        )
    record(app.state.sessions, assistant, "primary", "", (4, 5), day + 1)
    record(app.state.sessions, assistant, "primary", "", (6, 7), day)
    with app.state.sessions() as db:
        row = db.get(AssistantTokenUsage, (assistant, "primary"))
        assert row.today_input_tokens == 4 and row.total_input_tokens == 42
        assert row.today_reported == 1 and row.total_reported == 18
    capture = Capture()
    token = current.set(capture)
    try:
        cloud_usage({"prompt_tokens": True, "completion_tokens": 5})
        assert capture.counts is None
        cloud_usage(
            {
                "input_tokens": 3,
                "cache_creation_input_tokens": 4,
                "cache_read_input_tokens": 5,
                "output_tokens": 7,
            },
            claude=True,
        )
        assert capture.counts == (12, 7)
        local_usage({"prompt_eval_count": 13, "eval_count": 9})
        assert capture.counts == (13, 9)
    finally:
        current.reset(token)


def test_claude_stream_cumulative_usage():
    async def run():
        events = [
            {
                "type": "message_start",
                "message": {
                    "usage": {"input_tokens": 5, "cache_read_input_tokens": 3, "output_tokens": 1}
                },
            },
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Answer [1]"}},
            {
                "type": "message_delta",
                "usage": {"output_tokens": 7},
                "delta": {"stop_reason": "end_turn"},
            },
            {"type": "message_stop"},
        ]
        provider = CloudProvider(
            "claude",
            "test",
            "synthetic-key",
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200,
                    text="".join("data: " + json.dumps(e) + "\n\n" for e in events),
                    headers={"content-type": "text/event-stream"},
                )
            ),
        )
        capture = Capture()
        token = current.set(capture)
        try:
            assert [part async for part in provider.stream("question")] == ["Answer [1]"]
            assert capture.counts == (8, 7)
        finally:
            current.reset(token)

    asyncio.run(run())
