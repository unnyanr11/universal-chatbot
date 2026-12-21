"""Bounded document extraction. Never execute macros, formulas or remote links."""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree


def xml(archive, name):
    info = archive.getinfo(name)
    if info.file_size > 8_000_000:
        raise ValueError("XML exceeds extraction budget")
    data = archive.read(info)
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ValueError("XML declarations are unsupported")
    return ElementTree.fromstring(data)


def bounded_archive(data):
    archive = zipfile.ZipFile(io.BytesIO(data))
    entries = archive.infolist()
    if len(entries) > 1000 or sum(e.file_size for e in entries) > 32_000_000:
        archive.close()
        raise ValueError("Archive exceeds extraction budget")
    return archive


def workbook_pages(data):
    """Index stored cells, never evaluate formulas or fetch external references."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with bounded_archive(data) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            for item in xml(archive, "xl/sharedStrings.xml").iter(ns + "si"):
                shared.append("".join(node.text or "" for node in item.iter(ns + "t")))
        workbook = xml(archive, "xl/workbook.xml")
        rels = xml(archive, "xl/_rels/workbook.xml.rels")
        paths = {
            r.get("Id"): r.get("Target", "") for r in rels if r.get("TargetMode") != "External"
        }
        sheets = list(workbook.iter(ns + "sheet"))
        if len(sheets) > 30:
            raise ValueError("Too many worksheets")
        pages = []
        for number, sheet in enumerate(sheets, 1):
            path = paths.get(
                sheet.get(
                    "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                ),
                "",
            )
            path = path.lstrip("/") if path.startswith("/") else "xl/" + path
            if not re.fullmatch(r"xl/worksheets/[^/]+\.xml", path):
                continue
            rows = [f"Worksheet: {sheet.get('name', 'Sheet')}"]
            for row in xml(archive, path).iter(ns + "row"):
                values = []
                for cell in row.iter(ns + "c"):
                    kind = cell.get("t")
                    value = cell.findtext(ns + "v", "")
                    if kind == "s":
                        value = shared[int(value)] if value else ""
                    elif kind == "inlineStr":
                        value = "".join(t.text or "" for t in cell.iter(ns + "t"))
                    elif kind == "b":
                        value = "true" if value == "1" else "false"
                    if value:
                        values.append(f"{cell.get('r', '')}: {value}")
                if values:
                    rows.append(" | ".join(values))
                if len(rows) > 10000:
                    raise ValueError("Worksheet exceeds row budget")
            pages.append((number, "\n".join(rows)))
        return pages


def ocr_image(data):
    if os.getenv("OCR_ENABLED") != "1":
        raise ValueError("OCR is not enabled by the operator")
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        if image.width * image.height > 12_000_000 or image.format not in {"PNG", "JPEG", "PPM"}:
            raise ValueError("Unsupported or oversized image")
        image.load()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input.png"
            image.convert("RGB").save(path)
            result = subprocess.run(
                ["tesseract", str(path), "stdout", "-l", "eng"],
                capture_output=True,
                timeout=8,
                check=True,
                env={"PATH": os.environ.get("PATH", ""), "OMP_THREAD_LIMIT": "1"},
            )
            return result.stdout.decode("utf-8")


def ocr_pdf_page(data, page):
    # Render only one selected page, at bounded dimensions. The enclosing
    # extractor has its own memory, CPU and wall-clock limits.
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "input.pdf"
        path.write_bytes(data)
        target = Path(folder) / "page"
        subprocess.run(
            [
                "pdftoppm",
                "-f",
                str(page),
                "-l",
                str(page),
                "-scale-to",
                "1800",
                "-singlefile",
                "-png",
                str(path),
                str(target),
            ],
            capture_output=True,
            timeout=5,
            check=True,
            env={"PATH": os.environ.get("PATH", "")},
        )
        return ocr_image(target.with_suffix(".png").read_bytes())


def extract(data: bytes, kind: str):
    if kind == "pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted or len(reader.pages) > 100:
            raise ValueError("Encrypted or oversized PDF")
        pages = []
        scanned = 0
        for number, page in enumerate(reader.pages, 1):
            stream = page.get_contents()
            if stream and len(stream.get_data()) > 8_000_000:
                raise ValueError("PDF page exceeds extraction budget")
            text = page.extract_text() or ""
            if not text.strip() and os.getenv("OCR_ENABLED") == "1":
                scanned += 1
                if scanned > 3:
                    raise ValueError("Split scanned PDFs into at most three scanned pages")
                text = ocr_pdf_page(data, number)
            pages.append((number, text))
    elif kind == "docx":
        with bounded_archive(data) as archive:
            document = xml(archive, "word/document.xml")
            namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            text = "\n\n".join(
                "".join(t.text or "" for t in paragraph.iter(namespace + "t"))
                for paragraph in document.iter(namespace + "p")
            )
            pages = [(1, text)]
    elif kind == "xlsx":
        pages = workbook_pages(data)
    elif kind in {"png", "jpg", "jpeg"}:
        pages = [(1, ocr_image(data))]
    else:
        text = data.decode("utf-8")
        if "\x00" in text:
            raise ValueError("Binary content is not text")
        pages = [(1, text)]
    result = []
    total = 0
    for page, text in pages:
        text = text.strip()
        total += len(text)
        if total > 500_000:
            raise ValueError("Extracted text exceeds budget")
        # Pack short adjacent paragraphs, splitting long passages at a word
        # boundary when possible. Retain an overlap in oversized paragraphs.
        buffer = ""
        for paragraph in re.split(r"\n\s*\n", text):
            paragraph = paragraph.strip()
            if buffer and len(buffer) + len(paragraph) + 2 > 1000:
                result.append({"page": page, "text": buffer})
                buffer = ""
            while len(paragraph) > 1000:
                end = paragraph.rfind(" ", 700, 1000)
                end = end if end > 0 else 1000
                result.append({"page": page, "text": paragraph[:end].strip()})
                paragraph = paragraph[max(1, end - 100) :].strip()
            if paragraph:
                buffer = (buffer + "\n\n" + paragraph).strip()
        if buffer:
            result.append({"page": page, "text": buffer})
    if not result:
        raise ValueError("No extractable text; scanned documents require OCR")
    return result


if __name__ == "__main__":
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
        resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
    except ImportError:
        pass
    try:
        print(json.dumps(extract(sys.stdin.buffer.read(2_000_001), sys.argv[1])))
    except Exception:
        sys.exit(2)
