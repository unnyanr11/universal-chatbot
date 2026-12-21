import io
import shutil
import zipfile

import pytest
from platform_api.extract import extract
from platform_api.worker import run_once
from test_foundation import auth
from test_integrations import enable, guest, publish
from test_knowledge import bot_id, upload_ready


def workbook():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Hours" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c r="A1" t="inlineStr"><is><t>Opening hours 08:30</t></is></c><c r="B1"><f>external()</f><v>4</v></c></row></sheetData></worksheet>',
        )
    return data.getvalue()


def test_excel_ingestion_and_evaluation(setup):
    client, app = setup
    owner = auth(client)
    root = f"/v1/assistants/{bot_id(client, owner)}"
    result = client.post(
        root + "/documents", headers=owner, files={"file": ("hours.xlsx", workbook())}
    )
    assert result.status_code == 202, result.text
    assert run_once(app.state.sessions)
    response = client.post(
        root + "/evaluate",
        headers=owner,
        json={
            "cases": [
                {"question": "Opening hours", "expected": "08:30"},
                {"question": "Refunds", "expected": "30 days"},
            ]
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["passed"] == 1
    assert response.json()["results"][1]["passed"] is False


def test_reviewed_sitemap_discovery(setup, monkeypatch):
    from platform_api import remote

    monkeypatch.setattr(
        remote,
        "fetch",
        lambda *a, **k: (
            200,
            "application/xml",
            b"<urlset><url><loc>https://business.example/a</loc></url><url><loc>https://other.example/b</loc></url><url><loc>http://business.example/c</loc></url><url><loc>https://business.example/a</loc></url></urlset>",
            "https://business.example/sitemap.xml",
        ),
    )
    client, app = setup
    owner = auth(client)
    root = f"/v1/assistants/{bot_id(client, owner)}"
    response = client.post(
        root + "/sitemap-discovery",
        headers=owner,
        json={"url": "https://business.example/sitemap.xml"},
    )
    assert response.status_code == 200
    assert response.json()["urls"] == ["https://business.example/a"]
    assert not client.get(root + "/documents", headers=owner).json()["items"]


def test_feedback_owned_aggregate_and_deletion(setup):
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    root = f"/v1/assistants/{assistant}"
    upload_ready(client, app, owner, assistant, "Opening hours are nine to five.")
    publish(client, owner, assistant)
    enable(client, owner, assistant)
    first = guest(client, assistant)
    other = guest(client, assistant)
    answer = client.post(root + "/chat", headers=first, json={"text": "Opening hours"}).json()
    payload = {"message_id": answer["message_id"], "helpful": True}
    assert client.post(root + "/feedback", headers=other, json=payload).status_code == 404
    assert client.get(root + "/knowledge-health", headers=first).status_code == 403
    assert client.post(root + "/feedback", headers=first, json=payload).status_code == 200
    assert (
        client.post(
            root + "/feedback", headers=first, json={**payload, "helpful": False}
        ).status_code
        == 200
    )
    assert client.get(root + "/knowledge-health", headers=owner).json()["not_helpful"] == 1
    assert (
        client.delete(
            root + "/conversations/" + answer["conversation_id"], headers=first
        ).status_code
        == 204
    )
    assert client.get(root + "/knowledge-health", headers=owner).json()["not_helpful"] == 0


def test_embedding_reuse_within_assistant(setup, monkeypatch):
    calls = []

    async def embed(url, model, texts):
        calls.extend(texts)
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setenv("OLLAMA_EMBED_MODEL", "test-model")
    monkeypatch.setattr("platform_api.worker.embed_texts", embed)
    client, app = setup
    owner = auth(client)
    assistant = bot_id(client, owner)
    common = "Opening hours " * 100
    upload_ready(client, app, owner, assistant, common + "\n\nFirst policy.", "first.txt")
    first_calls = set(calls)
    calls.clear()
    upload_ready(client, app, owner, assistant, common + "\n\nSecond policy.", "second.txt")
    assert calls and not set(calls).intersection(first_calls)


def test_optional_image_ocr(monkeypatch):
    from PIL import Image, ImageDraw, ImageFont

    if not shutil.which("tesseract"):
        pytest.skip("Optional OCR engine not installed")
    image = Image.new("RGB", (850, 180), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=52)
    draw.text((20, 40), "OPEN AT NINE", fill="black", font=font)
    data = io.BytesIO()
    image.save(data, format="PNG")
    monkeypatch.setenv("OCR_ENABLED", "0")
    with pytest.raises(ValueError):
        extract(data.getvalue(), "png")
    monkeypatch.setenv("OCR_ENABLED", "1")
    assert "OPEN AT NINE" in " ".join(c["text"] for c in extract(data.getvalue(), "png")).upper()


def test_duplicate_configuration_is_private_and_scoped(setup):
    client, app = setup
    h = auth(client)
    source = bot_id(client, h)
    publish(
        client,
        h,
        source,
        welcome_message="Welcome to our workshop",
        allowed_domains=["business.example"],
    )
    enable(client, h, source)
    response = client.post(
        "/v1/projects/cedar/assistants",
        headers=h,
        json={"name": "Private copy", "source_assistant_id": source},
    )
    assert response.status_code == 201, response.text
    root = f"/v1/assistants/{response.json()['id']}"
    config = client.get(root + "/configuration", headers=h).json()
    assert config["configuration"]["name"] == "Private copy"
    assert config["configuration"]["welcome_message"] == "Welcome to our workshop"
    assert config["configuration"]["allowed_domains"] == []
    assert config["published_version"] == 0
    assert client.get(root + "/documents", headers=h).json()["items"] == []
    assert not client.get(root + "/integration", headers=h).json()["enabled"]
    foreign = bot_id(client, auth(client, "harbor"), "harbor")
    assert (
        client.post(
            "/v1/projects/cedar/assistants",
            headers=h,
            json={"name": "Forbidden", "source_assistant_id": foreign},
        ).status_code
        == 404
    )
