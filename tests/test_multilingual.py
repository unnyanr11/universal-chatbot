"""Multilingual routing, Unicode lexical search and gradual index upgrades."""

from platform_api.database import Chunk, ChunkLexical, ChunkTerm
from platform_api.languages import choose_language, configured_languages
from platform_api.lexical import TOKENIZER_VERSION, backfill_once, tokens
from sqlalchemy import select, update
from test_foundation import auth
from test_integrations import enable, guest, publish
from test_knowledge import bot_id, upload_ready


def test_unicode_tokenizer_and_language_detection():
    assert tokens("दुकान सोमवार") == ["दुकान", "सोमवार"]
    assert tokens("cafe\u0301") == tokens("CAFÉ")
    assert tokens("营业时间") == ["营业", "业时", "时间"]
    assert choose_language("दुकान कब खुलती है?", ["en", "hi"]) == "hi"
    assert choose_language("営業時間は何時ですか", ["en", "zh", "ja"]) == "ja"
    assert choose_language("¿Dónde puedo pagar?", ["en", "es"]) == "es"
    assert choose_language("OK", ["fr", "en"]) == "fr"
    assert configured_languages(["HI-in", "en", "hi", "unknown"]) == ["hi", "en"]


def test_unicode_search_uses_legacy_fallback_and_rebuilds_stale_index(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    hindi = upload_ready(
        client, app, owner, assistant, "दुकान सोमवार सुबह नौ बजे खुलती है।", "hours-hi.txt"
    )
    chinese = upload_ready(client, app, owner, assistant, "营业时间每天九点开始。", "hours-zh.txt")

    def search(text):
        response = client.get(root + "/search", headers=owner, params={"q": text})
        assert response.status_code == 200, response.text
        return response.json()

    first, second = search("दुकान सोमवार"), search("营业时间")
    assert first["items"][0]["document_id"] == hindi
    assert second["items"][0]["document_id"] == chinese
    with app.state.sessions.begin() as db:
        db.execute(update(ChunkLexical).values(tokenizer_version=1, length=1))
        chunk = db.scalar(select(Chunk.id).where(Chunk.document_id == hindi))
        db.add(ChunkTerm(chunk_id=chunk, term="obsolete", frequency=900))
    assert search("दुकान सोमवार") == first
    assert search("营业时间") == second
    assert not search("obsolete")["items"]
    assert backfill_once(app.state.sessions)
    assert not backfill_once(app.state.sessions)
    with app.state.sessions() as db:
        assert db.get(ChunkLexical, chunk).tokenizer_version == TOKENIZER_VERSION
        assert db.get(ChunkTerm, ("obsolete", chunk)) is None
    assert search("दुकान सोमवार") == first
    assert search("营业时间") == second


def test_published_language_selection_and_cache_isolation(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "दुकान सोमवार सुबह नौ बजे खुलती है।", "hours-hi.txt")
    publish(client, owner, assistant, languages=["en", "hi"])
    enable(client, owner, assistant)
    visitor = guest(client, assistant)
    prompts = []

    class Provider:
        async def complete(self, prompt):
            prompts.append(prompt)
            return "Approved hours [1]."

    app.state.provider = Provider()

    def ask(language="auto", mode="auto"):
        return client.post(
            root + "/chat",
            headers=visitor,
            json={
                "text": "दुकान सोमवार कब खुलती है?",
                "mode": mode,
                "response_language": language,
            },
        )

    assert ask().json()["mode"] == "model"
    assert "Respond in Hindi." in prompts[-1]
    assert ask().json()["mode"] == "cached"
    assert ask("en").json()["mode"] == "model"
    assert "Respond in English." in prompts[-1]
    assert ask("en").json()["mode"] == "cached"
    assert ask("fr").status_code == 422
    assert len(prompts) == 2
    config = client.get(root + "/configuration", headers=owner).json()
    config["configuration"]["languages"] = ["fr"]
    assert (
        client.put(
            root + "/configuration",
            headers=owner,
            json={
                "revision": config["revision"],
                "configuration": config["configuration"],
            },
        ).status_code
        == 200
    )
    assert ask("fr").status_code == 422  # Unpublished settings do not affect visitors.
    assert ask("hi", "extractive").json()["citations"]
    assert len(prompts) == 2


def test_revision_17_migration_marks_existing_index_stale(tmp_path):
    from platform_api.database import connect
    from platform_api.migrate import migrate
    from sqlalchemy import text

    url = f"sqlite:///{tmp_path / 'old.db'}"
    engine, _ = connect(url)
    with engine.begin() as db:
        db.execute(text("CREATE TABLE schema_version (version INTEGER PRIMARY KEY)"))
        db.execute(text("INSERT INTO schema_version VALUES (17)"))
        db.execute(
            text("CREATE TABLE chunk_lexical (chunk_id TEXT PRIMARY KEY, length INTEGER NOT NULL)")
        )
        db.execute(text("INSERT INTO chunk_lexical VALUES ('old-row', 4)"))
    migrate(url)
    migrate(url)
    with engine.connect() as db:
        assert db.execute(text("SELECT tokenizer_version FROM chunk_lexical")).scalar() == 1
        assert db.execute(text("SELECT MAX(version) FROM schema_version")).scalar() == 20
    engine.dispose()
