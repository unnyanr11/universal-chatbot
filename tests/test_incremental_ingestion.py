"""Incremental ingestion reuses artifacts without transferring previous vectors/postings."""

import json

from platform_api.database import Chunk, ChunkLexical, ChunkTerm, Document, Embedding
from platform_api.incremental import reusable_chunks
from platform_api.lexical import index_chunks, tokens
from platform_api.worker import run_once
from sqlalchemy import event, select
from test_foundation import auth
from test_integrations import publish
from test_knowledge import bot_id, upload_ready


def test_revision_only_trains_changed_passages(setup, monkeypatch):
    client, app = setup
    headers = auth(client)
    assistant = bot_id(client, headers)
    root = f"/v1/assistants/{assistant}"
    model_calls, token_calls = [], []

    async def embed(url, model, texts):
        model_calls.extend(texts)
        return [[1.0, 0.0] for _ in texts]

    def count_tokens(text):
        token_calls.append(text)
        return tokens(text)

    monkeypatch.setenv("OLLAMA_EMBED_MODEL", "test-model")
    monkeypatch.setattr("platform_api.worker.embed_texts", embed)
    monkeypatch.setattr("platform_api.lexical.tokens", count_tokens)
    stable = " ".join(["Warranty"] * 100)  # 899 characters: one independent passage.
    old = " ".join(["Old opening hours"] * 40)
    new = " ".join(["New opening hours"] * 40)
    original = upload_ready(client, app, headers, assistant, stable + "\n\n" + old)
    publish(client, headers, assistant)
    model_calls.clear()
    token_calls.clear()
    queries = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement.lower())

    event.listen(app.state.engine, "before_cursor_execute", capture)
    try:
        current = client.get(root + f"/documents/{original}/edit", headers=headers).json()
        staged = client.post(
            root + f"/documents/{original}/revisions",
            headers=headers,
            json={"content": stable + "\n\n" + new, "expected_hash": current["hash"]},
        )
        assert staged.status_code == 202, staged.text
        replacement = staged.json()["id"]
        assert run_once(app.state.sessions)
    finally:
        event.remove(app.state.engine, "before_cursor_execute", capture)
    assert model_calls == [new]
    assert token_calls == [new]
    lookups = [sql for sql in queries if "requested_passages" in sql]
    assert len(lookups) == 2
    assert all(
        "embeddings.vector" not in sql and "chunk_terms.frequency" not in sql for sql in lookups
    )
    assert any("insert into embeddings" in sql and "embedding_copies" in sql for sql in queries)
    assert any("insert into chunk_terms" in sql and "reuse_pairs" in sql for sql in queries)
    with app.state.sessions() as db:
        records = db.execute(
            select(Chunk, Embedding.vector, ChunkLexical.length)
            .join(Embedding, Embedding.chunk_id == Chunk.id)
            .join(ChunkLexical, ChunkLexical.chunk_id == Chunk.id)
            .where(Chunk.document_id == replacement)
            .order_by(Chunk.ordinal)
        ).all()
        assert [row[0].text for row in records] == [stable, new]
        assert all(json.loads(row.vector) == [1.0, 0.0] for row in records)
        assert records[0].length == 100
        terms = db.scalars(select(ChunkTerm).where(ChunkTerm.chunk_id == records[0][0].id)).all()
        assert [(term.term, term.frequency) for term in terms] == [("warranty", 100)]
    # The existing immutable publication is unaffected until a new one is approved.
    result = client.get(root + "/search?q=warranty", headers=headers).json()["items"]
    assert result and all(item["document_id"] == original for item in result)
    assert (
        client.post(
            root + f"/documents/{replacement}/activate-revision", headers=headers
        ).status_code
        == 200
    )
    publish(client, headers, assistant)
    assert client.delete(root + "/documents/" + original, headers=headers).status_code == 204
    assert all(
        item["document_id"] == replacement
        for item in client.get(root + "/search?q=warranty", headers=headers).json()["items"]
    )
    # New source owns its copied rows, not references to deleted source data.
    with app.state.sessions() as db:
        assert (
            len(
                db.scalars(
                    select(Embedding).join(Chunk).where(Chunk.document_id == replacement)
                ).all()
            )
            == 2
        )


def test_lookup_is_scoped_and_has_no_duplicate_row_starvation(setup):
    client, app = setup
    owner = bot_id(client, auth(client))
    foreign = bot_id(client, auth(client, "harbor"), "harbor")
    with app.state.sessions.begin() as db:
        for assistant, title, texts in (
            (owner, "ordinary", ["repeat"] * 520 + ["distinct"]),
            (foreign, "foreign", ["other private source"]),
        ):
            doc = Document(
                assistant_id=assistant,
                title=title,
                content_hash=title,
                content=b"x",
                kind="txt",
                status="ready",
            )
            db.add(doc)
            db.flush()
            chunks = [
                Chunk(document_id=doc.id, ordinal=i, page=1, text=text)
                for i, text in enumerate(texts)
            ]
            db.add_all(chunks)
            db.flush()
            index_chunks(db, chunks)
            db.add_all(
                Embedding(chunk_id=chunk.id, model="same", vector="[1,0]") for chunk in chunks
            )
    with app.state.sessions() as db:
        desired = ["repeat", "distinct", "other private source", "repeat"]
        both = reusable_chunks(db, owner, desired, model="same")
        assert set(both) == {"repeat", "distinct"}
        assert reusable_chunks(db, owner, desired, model="different") == {}
        assert set(reusable_chunks(db, owner, desired)) == {"repeat", "distinct"}


def test_deleted_reuse_source_preserves_lexical_index(setup, monkeypatch):
    client, app = setup
    headers = auth(client)
    assistant = bot_id(client, headers)
    root = f"/v1/assistants/{assistant}"
    monkeypatch.setenv("OLLAMA_EMBED_MODEL", "test-model")

    async def embed(url, model, texts):
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr("platform_api.worker.embed_texts", embed)
    stable = " ".join(["Warranty"] * 100)
    original = upload_ready(client, app, headers, assistant, stable)

    async def removed(url, model, texts):
        assert stable not in texts
        assert client.delete(root + "/documents/" + original, headers=headers).status_code == 204
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr("platform_api.worker.embed_texts", removed)
    replacement = upload_ready(
        client, app, headers, assistant, stable + "\n\n" + " ".join(["changed policy"] * 50)
    )
    with app.state.sessions() as db:
        doc = db.get(Document, replacement)
        assert doc.status == "ready" and "reusable semantic source changed" in doc.error
        assert (
            db.scalars(select(Embedding).join(Chunk).where(Chunk.document_id == replacement)).all()
            == []
        )
        assert (
            len(
                db.scalars(
                    select(ChunkLexical).join(Chunk).where(Chunk.document_id == replacement)
                ).all()
            )
            == 2
        )
