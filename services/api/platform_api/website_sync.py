"""Opt-in website monitoring; detected changes require explicit owner review."""

import hashlib
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from .context import assistant_scope, database, require_writer
from .database import (
    ArchivedDocument,
    Document,
    DocumentOrganization,
    Job,
    PublicWorkspace,
    WebsiteWatch,
)
from .remote import RemoteError, read_page
from .runtime_policy import managed_assistants, managed_documents

router = APIRouter(prefix="/v1")


def watch_info(watch):
    return {
        "id": watch.id,
        "url": watch.url,
        "interval_hours": watch.interval_hours,
        "state": watch.state,
        "checked_at": watch.checked_at,
        "pending_hash": watch.pending_hash,
        "replacement_id": watch.replacement_id,
    }


def scoped_watch(db, scope, watch_id):
    require_writer(scope)
    watch = db.scalar(
        select(WebsiteWatch)
        .join(Document, Document.id == WebsiteWatch.document_id)
        .where(WebsiteWatch.id == watch_id, Document.assistant_id == scope[0].id)
        .with_for_update()
    )
    if not watch:
        raise HTTPException(404, "WEBSITE_WATCH_NOT_FOUND")
    return watch


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interval_hours: int = Field(ge=0, le=168)


@router.put("/assistants/{assistant_id}/website-watches/{watch_id}")
def schedule(watch_id: str, body: Schedule, scope=Depends(assistant_scope), db=Depends(database)):
    watch = scoped_watch(db, scope, watch_id)
    if body.interval_hours not in (0, 24, 168):
        raise HTTPException(422, "USE_DISABLED_DAILY_OR_WEEKLY")
    if watch.replacement_id:
        raise HTTPException(409, "WEBSITE_REVISION_PROCESSING")
    now = int(time.time())
    if body.interval_hours:
        watch.next_check = max(now, watch.checked_at + 3600, now + 120 if watch.lease else 0)
    else:
        watch.next_check = 0
    watch.interval_hours = body.interval_hours
    watch.lease = ""
    watch.state = (
        "changed" if watch.pending_hash else ("scheduled" if body.interval_hours else "disabled")
    )
    db.commit()
    return watch_info(watch)


@router.get("/assistants/{assistant_id}/website-watches/{watch_id}")
def review_change(watch_id: str, scope=Depends(assistant_scope), db=Depends(database)):
    watch = scoped_watch(db, scope, watch_id)
    document = db.get(Document, watch.document_id)
    return {
        **watch_info(watch),
        "current_text": document.content.decode("utf-8", errors="replace")[:42000],
        "pending_text": watch.pending_text,
        "pending_title": watch.pending_title,
    }


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pending_hash: str = Field(min_length=64, max_length=64)
    accepted: bool


@router.post("/assistants/{assistant_id}/website-watches/{watch_id}/review", status_code=202)
def approve(watch_id: str, body: Approval, scope=Depends(assistant_scope), db=Depends(database)):
    watch = scoped_watch(db, scope, watch_id)
    if not watch.pending_hash or watch.pending_hash != body.pending_hash or watch.replacement_id:
        raise HTTPException(409, "WEBSITE_REVIEW_CHANGED")
    # Compare-and-swap also protects SQLite, where row locks are not available.
    reservation = db.execute(
        update(WebsiteWatch)
        .where(
            WebsiteWatch.id == watch.id,
            WebsiteWatch.pending_hash == body.pending_hash,
            WebsiteWatch.replacement_id.is_(None),
        )
        .values(lease="", pending_hash="")
        .execution_options(synchronize_session=False)
        .returning(WebsiteWatch.id)
    ).scalar_one_or_none()
    if not reservation:
        raise HTTPException(409, "WEBSITE_REVIEW_CHANGED")
    if body.accepted:
        if (
            db.get(PublicWorkspace, scope[1].organization_id, with_for_update=True)
            and db.scalar(
                select(func.count())
                .select_from(Document)
                .where(Document.assistant_id == scope[0].id)
            )
            >= 50
        ):
            raise HTTPException(409, "SOURCE_LIMIT_REACHED")
        # Never reuse a different logical source, or mutate previously approved content.
        if db.scalar(
            select(Document.id).where(
                Document.assistant_id == scope[0].id, Document.content_hash == watch.pending_hash
            )
        ):
            raise HTTPException(409, "CONTENT_ALREADY_EXISTS_REMOVE_DUPLICATE_FIRST")
        replacement = Document(
            assistant_id=scope[0].id,
            title=watch.pending_title,
            content=(watch.pending_text + "\n\nSource URL: " + watch.url).encode(),
            content_hash=watch.pending_hash,
            kind="txt",
        )
        db.add(replacement)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "WEBSITE_REVIEW_CHANGED") from None
        watch.replacement_id = replacement.id
        db.add(Job(document_id=replacement.id))
    if not body.accepted:
        watch.dismissed_hash = body.pending_hash
    watch.pending_hash = watch.pending_text = watch.pending_title = ""
    watch.state = (
        "processing" if body.accepted else ("scheduled" if watch.interval_hours else "disabled")
    )
    watch.lease = ""
    db.commit()
    return watch_info(watch)


def check_once(sessions):
    """Claim one due watch and release the DB before DNS/HTTPS work."""
    from .runtime_policy import control_plane_only

    if control_plane_only():
        return False
    now = int(time.time())
    token = secrets.token_hex(16)
    with sessions.begin() as db:
        due = (
            select(WebsiteWatch.id)
            .join(Document, Document.id == WebsiteWatch.document_id)
            .where(
                Document.status == "ready",
                Document.id.not_in(select(ArchivedDocument.document_id)),
                Document.assistant_id.in_(managed_assistants()),
                WebsiteWatch.interval_hours > 0,
                WebsiteWatch.next_check <= now,
                WebsiteWatch.replacement_id.is_(None),
            )
            .order_by(WebsiteWatch.next_check, WebsiteWatch.id)
            .limit(1)
        )
        candidate = db.scalar(due)
        if not candidate:
            return False
        claim = db.execute(
            update(WebsiteWatch)
            .where(
                WebsiteWatch.id == candidate,
                WebsiteWatch.document_id.in_(managed_documents()),
                WebsiteWatch.document_id.not_in(select(ArchivedDocument.document_id)),
                WebsiteWatch.interval_hours > 0,
                WebsiteWatch.next_check <= now,
                WebsiteWatch.replacement_id.is_(None),
            )
            .values(lease=token, next_check=now + 120)
            .returning(WebsiteWatch.url)
        ).scalar_one_or_none()
    if not claim:
        return False
    try:
        page = read_page(claim)
        data = (page["text"] + "\n\nSource URL: " + claim).encode()
        fingerprint = hashlib.sha256(data).hexdigest()
    except (RemoteError, ValueError):
        page, fingerprint = None, ""
    with sessions.begin() as db:
        watch = db.scalar(
            select(WebsiteWatch)
            .where(WebsiteWatch.id == candidate, WebsiteWatch.lease == token)
            .with_for_update()
        )
        if not watch:
            return True
        document = db.get(Document, watch.document_id)
        if not document:
            return True
        watch.checked_at = int(time.time())
        watch.next_check = watch.checked_at + watch.interval_hours * 3600
        watch.lease = ""
        if page is None:
            watch.state = "changed" if watch.pending_hash else "check_failed"
        elif fingerprint == document.content_hash:
            watch.pending_hash = watch.pending_title = watch.pending_text = ""
            watch.dismissed_hash = ""
            watch.state = "unchanged"
        elif fingerprint == watch.dismissed_hash:
            watch.pending_hash = watch.pending_title = watch.pending_text = ""
            watch.state = "dismissed"
        else:
            watch.pending_hash, watch.pending_title, watch.pending_text = (
                fingerprint,
                page["title"],
                page["text"],
            )
            watch.state = "changed"
    return True


def finish_revision(db, document):
    """Only a fully indexed new revision retires the old draft source."""
    watch = db.scalar(
        select(WebsiteWatch).where(WebsiteWatch.replacement_id == document.id).with_for_update()
    )
    if watch and document.status == "ready":
        labels = db.get(DocumentOrganization, watch.document_id)
        if labels and not db.get(DocumentOrganization, document.id):
            db.add(
                DocumentOrganization(
                    document_id=document.id, category=labels.category, tags=labels.tags
                )
            )
        db.add(ArchivedDocument(document_id=watch.document_id))
        watch.document_id = document.id
        watch.replacement_id = None
        watch.state = "scheduled" if watch.interval_hours else "disabled"
    elif watch:
        watch.state = "revision_failed"
