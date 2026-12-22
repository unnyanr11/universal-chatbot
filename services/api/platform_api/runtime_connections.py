"""Small runtime directory; links are never fetched or proxied by the platform."""

import json
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .context import database, identity, project_scope, require_writer
from .database import Assistant, AssistantSettings, Document, PublicWorkspace, RuntimeConnection
from .management import Configuration, audit, settings_record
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


@router.get("/legacy-profiles")
def legacy_profiles(scope=Depends(project_scope), db=Depends(database)):
    owner(scope)
    rows = db.execute(
        select(Assistant.id, Assistant.name)
        .where(Assistant.project_id == scope[0].id)
        .order_by(Assistant.name, Assistant.id)
        .limit(100)
    )
    return {"items": [{"id": id_, "name": name} for id_, name in rows]}


@router.get("/legacy-profiles/{assistant_id}")
def legacy_profile(assistant_id: str, scope=Depends(project_scope), db=Depends(database)):
    owner(scope)
    assistant = db.scalar(
        select(Assistant).where(Assistant.id == assistant_id, Assistant.project_id == scope[0].id)
    )
    if not assistant:
        raise HTTPException(404, "ASSISTANT_NOT_FOUND")
    # Only the vetted configuration fields are portable. Never export keys,
    # identities, conversations, document contents, or website authorizations.
    return Configuration.model_validate(
        {
            **settings_record(db, assistant)["configuration"],
            "allowed_domains": [],
            "workflow_triggers": [],
        }
    ).model_dump()


@router.post("/import-profile", status_code=201)
def import_profile(
    body: Configuration,
    scope=Depends(project_scope),
    session=Depends(identity),
    db=Depends(database),
):
    require_writer(scope)
    project = scope[0]
    if (
        db.get(PublicWorkspace, project.organization_id, with_for_update=True)
        and db.scalar(
            select(func.count()).select_from(Assistant).where(Assistant.project_id == project.id)
        )
        >= 10
    ):
        raise HTTPException(409, "ASSISTANT_LIMIT_REACHED")
    config = body.model_dump()
    config["allowed_domains"] = []
    config["workflow_triggers"] = []
    assistant = Assistant(
        project_id=project.id, name=body.name, welcome_message=body.welcome_message
    )
    db.add(assistant)
    db.flush()
    db.add(AssistantSettings(assistant_id=assistant.id, configuration=json.dumps(config)))
    audit(db, project.id, session.user_id, "portable_profile_imported", assistant.id)
    db.commit()
    return {
        "id": assistant.id,
        "name": assistant.name,
        "status": assistant.status,
        "welcome_message": assistant.welcome_message,
    }
