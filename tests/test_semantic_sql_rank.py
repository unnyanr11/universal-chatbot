"""Semantic ranking parity against the Python reference, on a real PostgreSQL fixture."""

import json

import pytest
from fastapi import HTTPException
from platform_api.database import ArchivedDocument, Chunk, Document, Embedding
from platform_api.semantic import candidates, postgres_rank, python_rank
from test_foundation import auth
from test_integrations import publish
from test_knowledge import bot_id


def test_postgres_semantic_top_k_scope_and_edge_cases(setup):
    client, app = setup
    if app.state.engine.dialect.name != "postgresql":
        pytest.skip("Requires the PostgreSQL CI service")
    headers = auth(client)
    assistant = bot_id(client, headers)
    foreign = bot_id(client, auth(client, "harbor"), "harbor")
    model = "synthetic"
    vector = [1.0, 0.0]
    with app.state.sessions.begin() as db:

        def add_source(owner, title, values, *, archived=False, status="ready"):
            document = Document(
                assistant_id=owner,
                title=title,
                content_hash=title,
                content=b"synthetic",
                kind="txt",
                status=status,
            )
            db.add(document)
            db.flush()
            if archived:
                db.add(ArchivedDocument(document_id=document.id))
            ids = []
            for ordinal, value in enumerate(values):
                chunk = Chunk(document_id=document.id, ordinal=ordinal, page=1, text=title)
                db.add(chunk)
                db.flush()
                db.add(Embedding(chunk_id=chunk.id, model=model, vector=json.dumps(value)))
                ids.append(chunk.id)
            return ids

        expected = add_source(
            assistant,
            "visible",
            [[1.0, 0.0]] * 25 + [[0.0, 0.0], [-1.0, 0.0], [1.0, 2.0, 3.0]],
        )[:20]
        add_source(foreign, "foreign", [[1.0, 0.0]])
        add_source(assistant, "archived", [[1.0, 0.0]], archived=True)
        add_source(assistant, "pending", [[1.0, 0.0]], status="queued")
    publish(client, headers, assistant)
    with app.state.sessions() as db:
        for preview in (True, False):
            statement = candidates(db, assistant, model, preview=preview)
            reference = python_rank(db, statement, vector)
            actual = postgres_rank(db, statement, vector)
            assert [item["chunk_id"] for item in actual] == expected
            assert len(actual) == 20
            assert actual == reference
            angled = postgres_rank(db, statement, [1.0, 1.0])
            assert [item["chunk_id"] for item in angled] == expected
            assert [item["score"] for item in angled] == pytest.approx([2**-0.5] * 20)
            assert postgres_rank(db, statement, [0.0, 0.0]) == []
        with pytest.raises(HTTPException) as exc:
            postgres_rank(db, candidates(db, assistant, "missing"), vector)
        assert exc.value.status_code == 409
