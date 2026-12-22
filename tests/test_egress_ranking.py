from platform_api import knowledge
from platform_api.database import Chunk, Document
from platform_api.lexical import index_chunks
from sqlalchemy import event
from test_foundation import auth
from test_knowledge import bot_id


def test_indexed_sql_ranking_matches_fallback_and_limits_result_rows(setup, monkeypatch):
    client, app = setup
    assistant = bot_id(client, auth(client))
    with app.state.sessions.begin() as db:
        doc = Document(
            assistant_id=assistant,
            title="Terms",
            content_hash="egress-test",
            content=b"x",
            kind="txt",
            status="ready",
        )
        db.add(doc)
        db.flush()
        chunks = [
            Chunk(
                document_id=doc.id,
                ordinal=i,
                page=1,
                text=f"warranty repair topic{i} extra words" if i % 3 == 0 else f"other topic{i}",
            )
            for i in range(180)
        ]
        db.add_all(chunks)
        db.flush()
        index_chunks(db, chunks)
    with app.state.sessions() as db:
        optimized = knowledge.retrieve(db, assistant, "warranty repair")
        original = knowledge.indexed_rank
        monkeypatch.setattr(
            knowledge,
            "indexed_rank",
            lambda session, corpus, terms, stats, limit: knowledge.legacy_rank(
                session, corpus, terms, limit
            ),
        )
        assert knowledge.retrieve(db, assistant, "warranty repair") == optimized
        monkeypatch.setattr(knowledge, "indexed_rank", original)
        assert optimized
    sql = []
    engine = app.state.sessions.kw["bind"]

    def capture(conn, cursor, stmt, parameters, context, executemany):
        sql.append(stmt.lower())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        with app.state.sessions() as db:
            knowledge.retrieve(db, assistant, "warranty repair")
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert any("matching_postings" in statement and "limit" in statement for statement in sql)
    assert not any(statement.startswith("select documents.content") for statement in sql)
    # Indexed ranking itself returns at most 20 candidate rows + 1 aggregate,
    # versus 180 corpus rows and 120 posting rows on this fully indexed fixture.
