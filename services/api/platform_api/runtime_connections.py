"""Small runtime directory; links are never fetched or proxied by the platform."""

from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .context import database, project_scope
from .database import Assistant, Document, RuntimeConnection
from .runtime_policy import external_workspace

router = APIRouter(prefix="/v1/projects/{project_id}/runtime")


class RuntimeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    url: str = Field(max_length=300)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value):
        if not value:
            return ""
        if any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value:
            raise ValueError("Invalid URL")
        parts = urlsplit(value)
        if (
            not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.query
            or parts.fragment
            or parts.path not in ("", "/")
            or parts.scheme not in ("https", "http")
            or (parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1", "::1"))
            or parts.port == 0
        ):
            raise ValueError("Supply an HTTPS origin or a local loopback HTTP origin")
        return value.rstrip("/")


def owner(scope):
    if scope[1].role not in {"owner", "administrator"}:
        raise HTTPException(403, "RUNTIME_ADMIN_REQUIRED")


def info(db, project):
    row = db.get(RuntimeConnection, project.id)
    return {
        "url": row.url if row else "",
        "required": external_workspace(db, project.organization_id),
    }


@router.get("")
def get_runtime(scope=Depends(project_scope), db=Depends(database)):
    return info(db, scope[0])


@router.put("")
def save_runtime(body: RuntimeInput, scope=Depends(project_scope), db=Depends(database)):
    owner(scope)
    if body.url:
        insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
        db.execute(
            insert(RuntimeConnection)
            .values(project_id=scope[0].id, url=body.url)
            .on_conflict_do_update(
                index_elements=[RuntimeConnection.project_id], set_={"url": body.url}
            )
        )
    else:
        existing = db.get(RuntimeConnection, scope[0].id)
        if existing:
            db.delete(existing)
    db.commit()
    return info(db, scope[0])


@router.get("/legacy-sources")
def legacy_sources(scope=Depends(project_scope), db=Depends(database)):
    owner(scope)
    rows = db.execute(
        select(Document.id, Document.title, Document.status, Assistant.name)
        .join(Assistant, Assistant.id == Document.assistant_id)
        .where(Assistant.project_id == scope[0].id)
        .order_by(Document.created_at, Document.id)
        .limit(500)
    )
    return {
        "items": [
            {"id": id_, "title": title, "status": status, "assistant": name}
            for id_, title, status, name in rows
        ]
    }


@router.get("/legacy-sources/{document_id}")
def download_source(document_id: str, scope=Depends(project_scope), db=Depends(database)):
    owner(scope)
    row = db.scalar(
        select(Document)
        .join(Assistant)
        .where(Document.id == document_id, Assistant.project_id == scope[0].id)
    )
    if not row:
        raise HTTPException(404, "DOCUMENT_NOT_FOUND")
    # Existing source uploads are already bounded at 2 MB. Force download,
    # not inline display, including legacy imported text.
    filename = row.title + (
        ".txt"
        if row.kind == "txt" and not row.title.lower().endswith((".txt", ".md", ".csv"))
        else ""
    )
    return Response(
        row.content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
            "Cache-Control": "no-store",
        },
    )


@router.delete("/legacy-sources/{document_id}", status_code=204)
def delete_legacy_source(document_id: str, scope=Depends(project_scope), db=Depends(database)):
    owner(scope)
    assistant = db.scalar(
        select(Assistant)
        .join(Document)
        .where(Document.id == document_id, Assistant.project_id == scope[0].id)
    )
    if not assistant:
        raise HTTPException(404, "DOCUMENT_NOT_FOUND")
    from .knowledge import remove_document

    remove_document(document_id, (assistant, scope[1]), db)
