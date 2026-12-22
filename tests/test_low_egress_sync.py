from platform_api.database import Document
from sqlalchemy import event
from test_foundation import auth
from test_integrations import enable, publish
from test_knowledge import bot_id


def test_conditional_configuration_skips_blob_and_checks_auth(setup):
    client, app = setup
    h = auth(client)
    assistant = bot_id(client, h)
    root = f"/v1/assistants/{assistant}"
    publish(client, h, assistant)
    first = client.get(root + "/configuration", headers=h)
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
    tag = first.headers["etag"]
    seen = []
    engine = app.state.sessions.kw["bind"]

    def capture(conn, cursor, statement, params, context, executemany):
        seen.append(statement.lower())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        same = client.get(root + "/configuration", headers={**h, "If-None-Match": tag})
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert same.status_code == 304 and same.content == b""
    assert not any("assistant_settings.configuration" in sql for sql in seen)
    assert client.get(root + "/configuration", headers={"If-None-Match": tag}).status_code == 401
    assert (
        client.get(
            root + "/configuration", headers={**auth(client, "harbor"), "If-None-Match": tag}
        ).status_code
        == 404
    )
    current = first.json()
    saved = client.put(
        root + "/configuration",
        headers=h,
        json={
            "revision": current["revision"],
            "configuration": {**current["configuration"], "name": "Renamed draft"},
        },
    )
    assert saved.status_code == 200
    changed = client.get(root + "/configuration", headers={**h, "If-None-Match": tag})
    assert changed.status_code == 200 and changed.headers["etag"] != tag
    assert changed.json()["configuration"]["name"] == "Renamed draft"
    client.delete("/v1/me/sessions", headers=h)
    assert (
        client.get(
            root + "/configuration", headers={**h, "If-None-Match": changed.headers["etag"]}
        ).status_code
        == 401
    )


def test_public_appearance_reuse_requires_current_publication_and_live_integration(setup):
    client, app = setup
    h = auth(client)
    assistant = bot_id(client, h)
    guest_url = f"/v1/public/assistants/{assistant}/sessions"
    publish(
        client,
        h,
        assistant,
        description="Not appearance metadata",
        allowed_domains=["test.example"],
    )
    enable(client, h, assistant)
    first = client.post(guest_url, json={"compact_configuration": True})
    assert first.status_code == 201, first.text
    payload = first.json()
    tag = payload["configuration_etag"]
    config = payload["configuration"]
    assert config["name"] and "allowed_domains" not in config and "description" not in config
    assert payload["configuration_unchanged"] is False
    seen = []
    engine = app.state.sessions.kw["bind"]

    def capture(conn, cursor, statement, params, context, executemany):
        seen.append(statement.lower())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        same = client.post(
            guest_url, json={"compact_configuration": True, "configuration_etag": tag}
        )
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert same.status_code == 201, same.text
    assert same.json()["configuration_unchanged"] is True and same.json()["configuration"] is None
    assert same.json()["access_token"] != payload["access_token"]
    assert not any("assistant_versions.configuration" in sql for sql in seen)
    # The old wire format remains intact for external integrations.
    legacy = client.post(guest_url, json={}).json()
    assert legacy["configuration"]["description"] == "Not appearance metadata"
    assert "configuration_etag" not in legacy
    publish(client, h, assistant, name="New public display")
    updated = client.post(
        guest_url, json={"compact_configuration": True, "configuration_etag": tag}
    ).json()
    assert updated["configuration"]["name"] == "New public display"
    assert updated["configuration_etag"] != tag
    enable(client, h, assistant, enabled=False)
    assert (
        client.post(
            guest_url,
            json={
                "compact_configuration": True,
                "configuration_etag": updated["configuration_etag"],
            },
        ).status_code
        == 404
    )


def test_progress_returns_only_requested_status_and_is_tenant_scoped(setup):
    client, app = setup
    h = auth(client)
    aid = bot_id(client, h)
    other = bot_id(client, auth(client, "harbor"), "harbor")
    with app.state.sessions.begin() as db:
        db.add_all(
            [
                Document(
                    id="pending-test",
                    assistant_id=aid,
                    title="Some private title",
                    content_hash="one",
                    content=b"private",
                    kind="txt",
                    status="queued",
                ),
                Document(
                    id="ready-test",
                    assistant_id=aid,
                    title="Ready",
                    content_hash="two",
                    content=b"private",
                    kind="txt",
                    status="ready",
                ),
                Document(
                    id="foreign-test",
                    assistant_id=other,
                    title="Foreign",
                    content_hash="three",
                    content=b"private",
                    kind="txt",
                    status="queued",
                ),
            ]
        )
    url = f"/v1/assistants/{aid}/documents/progress"
    response = client.post(
        url, headers=h, json={"ids": ["pending-test", "foreign-test", "not-found"]}
    )
    assert response.status_code == 200
    assert response.json() == {"items": [{"id": "pending-test", "status": "queued"}]}
    with app.state.sessions.begin() as db:
        db.get(Document, "pending-test").status = "ready"
    assert client.post(url, headers=h, json={"ids": ["pending-test"]}).json() == {
        "items": [{"id": "pending-test", "status": "ready"}]
    }
    assert (
        client.post(url, headers=auth(client, "harbor"), json={"ids": ["pending-test"]}).status_code
        == 404
    )
    assert client.post(url, headers=h, json={"ids": ["pending-test"] * 101}).status_code == 422
