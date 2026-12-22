"""Shared customer-runtime vector storage and mixed-format retrieval."""

import json
import os

import pytest
from platform_api.database import Chunk, Document, Embedding, EmbeddingPayload
from platform_api.embedding_storage import payload_identity
from platform_api.semantic import candidates, postgres_rank, python_rank
from platform_api.vector_index import build_index, hnsw_rank, index_schema
from sqlalchemy import func, select, text
from test_foundation import auth
from test_integrations import publish
from test_knowledge import bot_id, upload_ready


def test_dedup_reuses_legacy_and_shared_vectors_and_deletes_only_orphans(setup, monkeypatch):
    client, app = setup
    headers = auth(client)
    assistant = bot_id(client, headers)
    model = "shared-test"
    monkeypatch.setenv("OLLAMA_EMBED_MODEL", model)
    calls = []

    async def embed(url, model, texts):
        calls.extend(texts)
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr("platform_api.worker.embed_texts", embed)
    common = " ".join(["warranty"] * 100)
    legacy = upload_ready(client, app, headers, assistant, common)
    monkeypatch.setenv("EMBEDDING_DEDUP", "1")
    first = upload_ready(
        client, app, headers, assistant, common + "\n\n" + " ".join(["first policy"] * 40)
    )
    second = upload_ready(
        client, app, headers, assistant, common + "\n\n" + " ".join(["second policy"] * 40)
    )
    assert calls.count(common) == 1
    key = payload_identity(assistant, model, common)
    with app.state.sessions() as db:
        assert db.get(EmbeddingPayload, key).vector == "[1.0, 0.0]"
        assert db.scalar(select(func.count()).select_from(EmbeddingPayload)) == 3
        rows = db.scalars(select(Embedding).where(Embedding.payload_id == key)).all()
        assert len(rows) == 2 and all(row.vector == "[]" for row in rows)
        statement = candidates(db, assistant, model)
        baseline = python_rank(db, statement, [1.0, 0.0])
        assert len(baseline) == 5
        if db.bind.dialect.name == "postgresql":
            assert postgres_rank(db, statement, [1.0, 0.0]) == baseline
    # Switching back to inline writes does not lose previously pooled vectors.
    monkeypatch.setenv("EMBEDDING_DEDUP", "0")
    root = f"/v1/assistants/{assistant}/documents/"
    assert client.delete(root + legacy, headers=headers).status_code == 204
    third = upload_ready(
        client, app, headers, assistant, common + "\n\n" + " ".join(["third policy"] * 40)
    )
    assert calls.count(common) == 1
    with app.state.sessions() as db:
        reused = db.scalar(
            select(Embedding).join(Chunk).where(Chunk.document_id == third, Chunk.text == common)
        )
        assert reused.payload_id is None and json.loads(reused.vector) == [1.0, 0.0]
    assert client.delete(root + first, headers=headers).status_code == 204
    with app.state.sessions() as db:
        assert db.get(EmbeddingPayload, key) is not None
    assert client.delete(root + second, headers=headers).status_code == 204
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(EmbeddingPayload)) == 0
        assert len(python_rank(db, candidates(db, assistant, model), [1.0, 0.0])) == 2


def test_payload_scope_model_and_publication(setup, monkeypatch):
    client, app = setup
    headers = auth(client)
    assistant = bot_id(client, headers)
    other = client.post(
        "/v1/projects/cedar/assistants", headers=headers, json={"name": "Other"}
    ).json()["id"]
    monkeypatch.setenv("EMBEDDING_DEDUP", "1")
    monkeypatch.setenv("OLLAMA_EMBED_MODEL", "model-a")

    async def embed(url, model, texts):
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr("platform_api.worker.embed_texts", embed)
    first = upload_ready(client, app, headers, assistant, "Same warranty")
    upload_ready(client, app, headers, other, "Same warranty")
    publish(client, headers, assistant)
    monkeypatch.setenv("OLLAMA_EMBED_MODEL", "model-b")
    upload_ready(client, app, headers, assistant, "New warranty")
    with app.state.sessions() as db:
        assert db.scalar(select(func.count()).select_from(EmbeddingPayload)) == 3
        assert db.get(EmbeddingPayload, payload_identity(assistant, "model-a", "Same warranty"))
        assert db.get(EmbeddingPayload, payload_identity(other, "model-a", "Same warranty"))
        result = python_rank(db, candidates(db, assistant, "model-a"), [1.0, 0.0])
        chunks = db.scalars(
            select(Chunk).where(Chunk.id.in_([x["chunk_id"] for x in result]))
        ).all()
        assert len(chunks) == 1 and chunks[0].document_id == first


def test_shared_hnsw_index_and_mixed_fallback(setup):
    client, app = setup
    if app.state.engine.dialect.name != "postgresql" or os.getenv("TEST_PGVECTOR") != "1":
        pytest.skip("Requires pgvector CI")
    headers = auth(client)
    assistant = bot_id(client, headers)
    model = "model"
    with app.state.engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public"))
    with app.state.sessions.begin() as db:
        doc = Document(
            assistant_id=assistant,
            title="shared",
            content_hash="shared",
            content=b"x",
            kind="txt",
            status="ready",
        )
        db.add(doc)
        db.flush()
        expected = []
        for i in range(25):
            chunk = Chunk(document_id=doc.id, ordinal=i, page=1, text=f"passage {i}")
            key = payload_identity(assistant, model, chunk.text)
            db.add_all(
                [
                    chunk,
                    EmbeddingPayload(
                        id=key,
                        assistant_id=assistant,
                        model=model,
                        vector=json.dumps([1.0, 0.01 * i]),
                    ),
                ]
            )
            db.flush()
            db.add(Embedding(chunk_id=chunk.id, model=model, vector="[]", payload_id=key))
            expected.append(chunk.id)
    build_index(app.state.engine, 2)
    with app.state.sessions() as db:
        assert index_schema(db, 2, shared=True) == "public"
        actual = hnsw_rank(db, assistant, model, [1.0, 0.0])
        assert actual and [item["chunk_id"] for item in actual] == expected[:20]
    with app.state.sessions.begin() as db:
        raw = Chunk(document_id=doc.id, ordinal=25, page=1, text="inline")
        db.add(raw)
        db.flush()
        db.add(Embedding(chunk_id=raw.id, model=model, vector="[1,0]"))
    with app.state.sessions() as db:
        assert hnsw_rank(db, assistant, model, [1.0, 0.0]) is None
        assert len(postgres_rank(db, candidates(db, assistant, model), [1.0, 0.0])) == 20


def test_schema_20_upgrade_preserves_inline_vectors(tmp_path):
    from platform_api.database import connect
    from platform_api.migrate import migrate

    url = f"sqlite:///{tmp_path / 'legacy.db'}"
    engine, _ = connect(url)
    with engine.begin() as db:
        db.execute(text("CREATE TABLE schema_version (version INTEGER PRIMARY KEY)"))
        db.execute(text("INSERT INTO schema_version VALUES (20)"))
        db.execute(
            text(
                "CREATE TABLE embeddings (id TEXT PRIMARY KEY, chunk_id TEXT, model TEXT, vector TEXT)"
            )
        )
        db.execute(text("INSERT INTO embeddings VALUES ('old', 'chunk', 'model', '[1,0]')"))
    migrate(url)
    migrate(url)
    with engine.connect() as db:
        assert db.execute(text("SELECT vector, payload_id FROM embeddings")).one() == (
            "[1,0]",
            None,
        )
        assert db.scalar(text("SELECT MAX(version) FROM schema_version")) == 21
    engine.dispose()
