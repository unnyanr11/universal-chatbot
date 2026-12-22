"""Optional pgvector integration: actual extension and index on an isolated test database."""

import json
import os

import pytest
from platform_api.database import ArchivedDocument, Chunk, Document, Embedding
from platform_api.vector_index import build_index, dimension, hnsw_rank, index_schema
from sqlalchemy import text
from test_foundation import auth
from test_integrations import publish
from test_knowledge import bot_id


@pytest.mark.parametrize("value", [0, -1, 2001, "x", "2); DROP TABLE embeddings; --"])
def test_index_dimensions_are_bounded(value):
    with pytest.raises(ValueError):
        dimension(value)


def test_pgvector_scope_index_and_fallback(setup):
    client, app = setup
    if app.state.engine.dialect.name != "postgresql" or os.getenv("TEST_PGVECTOR") != "1":
        pytest.skip("Requires the isolated pgvector CI service")
    headers = auth(client)
    assistant = bot_id(client, headers)
    foreign = bot_id(client, auth(client, "harbor"), "harbor")
    model = "synthetic"
    with app.state.engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public"))

    with app.state.sessions.begin() as db:

        def add_source(owner, title, values, *, archived=False, status="ready", kind=model):
            doc = Document(
                assistant_id=owner,
                title=title,
                content_hash=title,
                content=b"synthetic",
                kind="txt",
                status=status,
            )
            db.add(doc)
            db.flush()
            if archived:
                db.add(ArchivedDocument(document_id=doc.id))
            ids = []
            for ordinal, value in enumerate(values):
                chunk = Chunk(document_id=doc.id, ordinal=ordinal, page=1, text=title)
                db.add(chunk)
                db.flush()
                db.add(Embedding(chunk_id=chunk.id, model=kind, vector=json.dumps(value)))
                ids.append(chunk.id)
            return ids

        approved = add_source(assistant, "approved", [[1.0, 0.01 * i] for i in range(25)])
        add_source(foreign, "foreign", [[1.0, 0.0]])
        add_source(assistant, "retired", [[1.0, 0.0]], archived=True)
        add_source(assistant, "queued", [[1.0, 0.0]], status="queued")
        add_source(assistant, "different model", [[1.0, 0.0]], kind="other")
        add_source(assistant, "mixed dimensions", [[1.0, 0.0, 0.0]])
        add_source(assistant, "zero", [[0.0, 0.0]])
    publish(client, headers, assistant)
    with app.state.sessions.begin() as db:
        draft = add_source(assistant, "new draft", [[1.0, 0.0]])[0]
    with app.state.sessions() as db:
        assert hnsw_rank(db, assistant, model, [1.0, 0.0]) is None
    assert build_index(app.state.engine, 2) == "uc_embeddings_hnsw_2"
    # Rerunning is safe, and subsequent inserts are automatically indexed.
    assert build_index(app.state.engine, 2) == "uc_embeddings_hnsw_2"
    with app.state.sessions() as db:
        assert index_schema(db, 2) == "public"
        result = hnsw_rank(db, assistant, model, [1.0, 0.0])
        assert result is not None
        assert [row["chunk_id"] for row in result] == approved[:20]
        assert all(0 < row["score"] <= 1.000001 for row in result)
        preview = hnsw_rank(db, assistant, model, [1.0, 0.0], preview=True)
        assert preview is not None and draft in {row["chunk_id"] for row in preview}
        assert hnsw_rank(db, foreign, model, [1.0, 0.0]) is None
        assert hnsw_rank(db, assistant, model, [0.0, 0.0]) is None
        assert hnsw_rank(db, assistant, model, [1.0, 0.0, 0.0]) is None
        db.execute(text("SET LOCAL enable_seqscan = off"))
        plan = (
            db.execute(
                text(
                    "EXPLAIN (COSTS OFF) SELECT chunk_id FROM embeddings "
                    "ORDER BY (CASE WHEN jsonb_array_length(vector::jsonb) = 2 "
                    "THEN vector::public.vector(2) END)::public.vector(2) OPERATOR(public.<=>) "
                    "'[1,0]'::public.vector(2) LIMIT 20"
                )
            )
            .scalars()
            .all()
        )
        assert any("uc_embeddings_hnsw_2" in line for line in plan)
