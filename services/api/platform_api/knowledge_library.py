"""Visual draft management; published content remains immutable."""

import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError

from .context import assistant_scope, database, require_writer
from .database import (
    ArchivedDocument,
    AssistantSettings,
    AssistantVersion,
    Document,
    DocumentOrganization,
    Job,
    PublicWorkspace,
    WebsiteWatch,
)

router = APIRouter(prefix="/v1/assistants/{assistant_id}/documents")


def organization_info(row):
    return {
        "category": row.category if row else "",
        "tags": json.loads(row.tags) if row else [],
        "organization_revision": row.revision if row else 0,
        "replaces_document_id": row.replaces_document_id if row else None,
    }


def published_ids(db, assistant_id):
    settings = db.get(AssistantSettings, assistant_id)
    if not settings or not settings.published_version:
        return set()
    version = db.scalar(
        select(AssistantVersion).where(
            AssistantVersion.assistant_id == assistant_id,
            AssistantVersion.number == settings.published_version,
        )
    )
    return (
        {(item["id"], item["hash"]) for item in json.loads(version.configuration)["knowledge"]}
        if version
        else set()
    )


def scoped_documents(db, assistant_id, ids):
    rows = list(
        db.scalars(
            select(Document)
            .where(Document.assistant_id == assistant_id, Document.id.in_(ids))
            .order_by(Document.id)
            .with_for_update()
        )
    )
    if len(rows) != len(set(ids)):
        raise HTTPException(404, "DOCUMENT_NOT_FOUND")
    return {row.id: row for row in rows}


def archive(db, ids):
    insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    db.execute(
        insert(ArchivedDocument).on_conflict_do_nothing(),
        [{"document_id": doc_id} for doc_id in ids],
    )


class OrganizationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    category: str = Field(default="", max_length=60)
    tags: list[str] = Field(default_factory=list, max_length=10)
    revision: int = Field(ge=0)

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, values):
        if any(not value.strip() or len(value.strip()) > 40 for value in values):
            raise ValueError("Tags must contain 1–40 characters")
        return list(dict.fromkeys(value.strip() for value in values))


@router.put("/{document_id}/organization")
def organize(
    document_id: str, body: OrganizationInput, scope=Depends(assistant_scope), db=Depends(database)
):
    require_writer(scope)
    scoped_documents(db, scope[0].id, [document_id])
    row = db.get(DocumentOrganization, document_id)
    if (row.revision if row else 0) != body.revision:
        raise HTTPException(409, "SOURCE_ORGANIZATION_CHANGED")
    if not row:
        row = DocumentOrganization(
            document_id=document_id, category=body.category, tags=json.dumps(body.tags)
        )
        db.add(row)
    else:
        changed = db.execute(
            update(DocumentOrganization)
            .where(
                DocumentOrganization.document_id == document_id,
                DocumentOrganization.revision == body.revision,
            )
            .values(category=body.category, tags=json.dumps(body.tags), revision=body.revision + 1)
        )
        if not changed.rowcount:
            raise HTTPException(409, "SOURCE_ORGANIZATION_CHANGED")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "SOURCE_ORGANIZATION_CHANGED") from None
    return organization_info(row)


class SelectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_ids: list[str] = Field(min_length=1, max_length=50)
    included: bool


@router.post("/draft-selection")
def select_draft(body: SelectionInput, scope=Depends(assistant_scope), db=Depends(database)):
    require_writer(scope)
    ids = list(dict.fromkeys(body.document_ids))
    rows = scoped_documents(db, scope[0].id, ids)
    if any(row.status != "ready" for row in rows.values()):
        raise HTTPException(409, "SOURCE_NOT_READY")
    if body.included:
        if db.scalar(
            select(DocumentOrganization.document_id)
            .where(
                DocumentOrganization.replaces_document_id.in_(ids),
            )
            .limit(1)
        ):
            raise HTTPException(409, "USE_LATEST_REVISION")
        parents = list(
            db.scalars(
                select(DocumentOrganization.replaces_document_id).where(
                    DocumentOrganization.document_id.in_(ids),
                    DocumentOrganization.replaces_document_id.is_not(None),
                )
            )
        )
        if parents and db.scalar(
            select(Document.id)
            .where(
                Document.id.in_(parents), Document.id.not_in(select(ArchivedDocument.document_id))
            )
            .limit(1)
        ):
            raise HTTPException(409, "USE_REVISION_ACTIVATION")
        # Never include both a revision and its predecessor together.
        if set(parents).intersection(ids):
            raise HTTPException(409, "USE_REVISION_ACTIVATION")
        db.execute(delete(ArchivedDocument).where(ArchivedDocument.document_id.in_(ids)))
    else:
        if db.scalar(
            select(WebsiteWatch.id)
            .where(
                or_(WebsiteWatch.document_id.in_(ids), WebsiteWatch.replacement_id.in_(ids)),
                or_(WebsiteWatch.interval_hours > 0, WebsiteWatch.replacement_id.is_not(None)),
            )
            .limit(1)
        ):
            raise HTTPException(409, "DISABLE_WEBSITE_SYNC_FIRST")
        archive(db, ids)
    db.commit()
    return {"updated": len(ids), "included": body.included}


def editable_document(db, assistant_id, document_id):
    doc = scoped_documents(db, assistant_id, [document_id])[document_id]
    if doc.kind not in {"txt", "md"} or doc.status != "ready" or db.get(ArchivedDocument, doc.id):
        raise HTTPException(409, "ONLY_ACTIVE_READY_TEXT_SOURCES")
    if db.scalar(
        select(WebsiteWatch.id)
        .where(or_(WebsiteWatch.document_id == doc.id, WebsiteWatch.replacement_id == doc.id))
        .limit(1)
    ):
        raise HTTPException(409, "EDIT_WEBSITE_FROM_REVIEW")
    return doc


@router.get("/{document_id}/edit")
def edit_source(document_id: str, scope=Depends(assistant_scope), db=Depends(database)):
    require_writer(scope)
    doc = editable_document(db, scope[0].id, document_id)
    content = doc.content.decode("utf-8")
    if len(content) > 100_000:
        raise HTTPException(409, "SOURCE_TOO_LARGE_FOR_EDITOR")
    return {"title": doc.title, "content": content, "hash": doc.content_hash}


class TextRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=100_000)
    expected_hash: str = Field(min_length=64, max_length=64)


@router.post("/{document_id}/revisions", status_code=202)
def stage_revision(
    document_id: str, body: TextRevision, scope=Depends(assistant_scope), db=Depends(database)
):
    require_writer(scope)
    doc = editable_document(db, scope[0].id, document_id)
    if doc.content_hash != body.expected_hash:
        raise HTTPException(409, "SOURCE_CHANGED")
    if not body.content.strip() or "\x00" in body.content:
        raise HTTPException(422, "INVALID_UTF8_TEXT")
    data = body.content.encode("utf-8")
    fingerprint = hashlib.sha256(data).hexdigest()
    if fingerprint == doc.content_hash:
        return {"id": doc.id, "unchanged": True}
    if db.scalar(
        select(DocumentOrganization.document_id).where(
            DocumentOrganization.replaces_document_id == doc.id
        )
    ):
        raise HTTPException(409, "REVISION_ALREADY_EXISTS")
    if (
        db.get(PublicWorkspace, scope[1].organization_id, with_for_update=True)
        and db.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.assistant_id == doc.assistant_id)
        )
        >= 50
    ):
        raise HTTPException(409, "SOURCE_LIMIT_REACHED")
    if db.scalar(
        select(Document.id).where(
            Document.assistant_id == doc.assistant_id, Document.content_hash == fingerprint
        )
    ):
        raise HTTPException(409, "CONTENT_ALREADY_EXISTS_REMOVE_DUPLICATE_FIRST")
    parent = db.get(DocumentOrganization, doc.id)
    replacement = Document(
        assistant_id=doc.assistant_id,
        title=doc.title,
        kind=doc.kind,
        content=data,
        content_hash=fingerprint,
    )
    db.add(replacement)
    try:
        db.flush()
        db.add_all(
            [
                Job(document_id=replacement.id),
                ArchivedDocument(document_id=replacement.id),
                DocumentOrganization(
                    document_id=replacement.id,
                    replaces_document_id=doc.id,
                    category=parent.category if parent else "",
                    tags=parent.tags if parent else "[]",
                ),
            ]
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "REVISION_ALREADY_EXISTS") from None
    return {"id": replacement.id, "unchanged": False}


@router.post("/{document_id}/activate-revision")
def activate_revision(document_id: str, scope=Depends(assistant_scope), db=Depends(database)):
    require_writer(scope)
    row = db.get(DocumentOrganization, document_id)
    if not row or not row.replaces_document_id:
        raise HTTPException(404, "REVISION_NOT_FOUND")
    ids = [document_id, row.replaces_document_id]
    docs = scoped_documents(db, scope[0].id, ids)
    if docs[document_id].status != "ready" or not db.get(ArchivedDocument, document_id):
        raise HTTPException(409, "REVISION_NOT_READY")
    if db.scalar(
        select(DocumentOrganization.document_id)
        .where(
            DocumentOrganization.replaces_document_id == document_id,
        )
        .limit(1)
    ):
        raise HTTPException(409, "USE_LATEST_REVISION")
    archive(db, [row.replaces_document_id])
    db.execute(delete(ArchivedDocument).where(ArchivedDocument.document_id == document_id))
    db.commit()
    return {"id": document_id, "included": True}
