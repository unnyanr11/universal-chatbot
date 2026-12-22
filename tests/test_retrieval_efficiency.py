"""Retrieval sends only candidate source metadata and skips empty hydration."""

from platform_api.database import Chunk, Document
from platform_api.knowledge import retrieve
from platform_api.lexical import index_chunks
from sqlalchemy import event
from test_foundation import auth
from test_knowledge import bot_id


def test_top_k_ties_and_empty_search_skip_hydration(setup):
    client, app = setup
    assistant = bot_id(client, auth(client))
    with app.state.sessions.begin() as db:
        doc = Document(
            assistant_id=assistant,
            title="Synthetic repeated passages",
            content_hash="synthetic-test",
            content=b"synthetic",
            kind="txt",
            status="ready",
        )
        db.add(doc)
        db.flush()
        chunks = [
            Chunk(document_id=doc.id, ordinal=i, page=1, text=f"Warranty policy reference {i:02}.")
            for i in range(35)
        ]
        db.add_all(chunks)
        db.flush()
        index_chunks(db, chunks)
        expected = [chunk.id for chunk in chunks[:20]]
    queries = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement)

    event.listen(app.state.engine, "before_cursor_execute", capture)
    try:
        with app.state.sessions() as db:
            results = retrieve(db, assistant, "warranty", limit=20)
        assert [item["chunk_id"] for item in results] == expected
        assert all(item["title"] == "Synthetic repeated passages" for item in results)
        assert any("documents.title" in statement for statement in queries)
        # The corpus metadata lookup does not transfer titles or source text.
        corpora = [statement for statement in queries if "SELECT anon_1.chunk_id" in statement]
        assert corpora and all("documents.title" not in statement for statement in corpora)
        queries.clear()
        with app.state.sessions() as db:
            assert retrieve(db, assistant, "nonexistentword") == []
        assert not any("documents.title" in statement for statement in queries)
    finally:
        event.remove(app.state.engine, "before_cursor_execute", capture)


def test_transcript_batches_reused_citations(setup):
    import json

    from platform_api.database import Conversation, Message

    client, app = setup
    headers = auth(client)
    assistant = bot_id(client, headers)
    with app.state.sessions.begin() as db:
        doc = Document(
            assistant_id=assistant,
            title="Test source",
            content_hash="batch-test",
            content=b"batched",
            kind="txt",
            status="ready",
        )
        conversation = Conversation(assistant_id=assistant, user_id="cedar")
        db.add_all([doc, conversation])
        db.flush()
        first = Chunk(document_id=doc.id, ordinal=0, page=1, text="First passage.")
        second = Chunk(document_id=doc.id, ordinal=1, page=1, text="Second passage.")
        db.add_all([first, second])
        db.flush()
        order = [second.id, first.id]
        for i in range(12):
            db.add(
                Message(
                    conversation_id=conversation.id,
                    role="assistant",
                    text=f"Answer {i}",
                    citation_ids=json.dumps(order),
                )
            )
        conversation_id = conversation.id
    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if "JOIN documents" in statement and "chunks.text" in statement:
            statements.append(statement)

    event.listen(app.state.engine, "before_cursor_execute", capture)
    try:
        result = client.get(
            f"/v1/assistants/{assistant}/conversations/{conversation_id}", headers=headers
        )
        assert result.status_code == 200, result.text
        assert len(result.json()["items"]) == 12
        assert all(
            [citation["chunk_id"] for citation in item["citations"]] == order
            for item in result.json()["items"]
        )
        assert len(statements) == 1
    finally:
        event.remove(app.state.engine, "before_cursor_execute", capture)
