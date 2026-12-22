"""Query-vector reuse must never bypass current retrieval authorization."""

from platform_api.inference import ProviderUnavailable
from platform_api.query_cache import QueryEmbeddingCache
from test_foundation import auth
from test_knowledge import bot_id, upload_ready


def test_cache_capacity_bytes_ttl_and_copy():
    now = [0.0]
    cache = QueryEmbeddingCache(capacity=2, max_bytes=24, ttl=10, clock=lambda: now[0])
    first = cache.key("a", "url", "model", "private query")
    second = cache.key("b", "url", "model", "private query")
    third = cache.key("a", "url", "other", "private query")
    assert first != second != third
    cache.remember(first, [1.234567890123456, 0])
    vector = cache.get(first)
    assert vector == [1.234567890123456, 0]
    vector[0] = 0
    assert cache.get(first)[0] == 1.234567890123456
    cache.remember(second, [1])
    cache.get(first)
    cache.remember(third, [2])
    assert cache.get(second) is None
    assert cache.get(first) is not None
    cache.remember(second, [0] * 4)  # Oversize vectors do not displace resident entries.
    assert cache.get(second) is None
    now[0] = 10
    assert cache.get(first) is None and cache.get(third) is None
    assert cache._bytes == 0


def test_semantic_query_cache_fresh_visibility_and_no_lexical_work(setup, monkeypatch):
    client, app = setup
    headers = auth(client)
    assistant = bot_id(client, headers)
    root = f"/v1/assistants/{assistant}"
    monkeypatch.setenv("OLLAMA_EMBED_MODEL", "cache-test")
    app.state.query_embedding_cache = QueryEmbeddingCache()
    calls = []

    async def embed(url, model, texts):
        calls.append((url, model, texts[0]))
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr("platform_api.worker.embed_texts", embed)
    monkeypatch.setattr("platform_api.semantic.embed_texts", embed)
    doc = upload_ready(client, app, headers, assistant, "Warranty lasts twelve months.")
    calls.clear()

    def unexpected(*args, **kwargs):
        raise AssertionError("Semantic-only retrieval must not call keyword ranking")

    monkeypatch.setattr("platform_api.knowledge.retrieve", unexpected)
    params = {"q": "guarantee", "method": "semantic"}
    first = client.get(root + "/search", headers=headers, params=params)
    second = client.get(root + "/search", headers=headers, params=params)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["items"][0]["document_id"] == doc
    assert len(calls) == 1

    response = client.post(
        root + "/chat",
        headers=headers,
        json={"text": "guarantee", "mode": "extractive", "retrieval": "semantic"},
    )
    assert response.status_code == 200, response.text
    assert len(calls) == 1

    assert client.delete(root + "/documents/" + doc, headers=headers).status_code == 204
    assert client.get(root + "/search", headers=headers, params=params).status_code == 409
    assert len(calls) == 1  # Cached vector, not an old citation or search result.
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://different-model:11434")
    assert client.get(root + "/search", headers=headers, params=params).status_code == 409
    assert len(calls) == 2


def test_failed_embedding_not_cached_and_disabled_default(setup, monkeypatch):
    client, app = setup
    headers = auth(client)
    assistant = bot_id(client, headers)
    root = f"/v1/assistants/{assistant}/search?q=guarantee&method=semantic"
    assert app.state.query_embedding_cache is None
    app.state.query_embedding_cache = QueryEmbeddingCache()
    monkeypatch.setenv("OLLAMA_EMBED_MODEL", "cache-test")
    calls = []

    async def embed(*args):
        calls.append(1)
        if len(calls) == 1:
            raise ProviderUnavailable("temporary")
        return [[1.0, 0.0]]

    monkeypatch.setattr("platform_api.semantic.embed_texts", embed)
    assert client.get(root, headers=headers).status_code == 503
    assert client.get(root, headers=headers).status_code == 409
    assert len(calls) == 2
