"""Control-plane boundaries for public tenants and their self-hosted runtimes."""

import os
import re

from fastapi import HTTPException
from sqlalchemy import false, select

from .database import (
    Assistant,
    Document,
    Membership,
    Project,
    PublicAccount,
    PublicWorkspace,
    RuntimeRestrictedAccount,
)


def control_plane_only():
    mode = os.getenv("PLATFORM_MODE", "runtime").strip().lower()
    if mode not in {"runtime", "control-plane"}:
        raise RuntimeError("PLATFORM_MODE must be runtime or control-plane")
    return mode == "control-plane"


def external_only():
    # A missing or misspelled setting must never silently enable shared execution.
    return (
        control_plane_only()
        or os.getenv("PUBLIC_WORKSPACE_RUNTIME", "").strip().lower() != "managed"
    )


def external_workspace(db, organization_id):
    return control_plane_only() or (
        external_only() and db.get(PublicWorkspace, organization_id) is not None
    )


def managed_projects():
    statement = select(Project.id)
    if control_plane_only():
        return statement.where(false())
    if external_only():
        statement = statement.where(
            Project.organization_id.not_in(select(PublicWorkspace.organization_id))
        )
    return statement


def managed_assistants():
    return select(Assistant.id).where(Assistant.project_id.in_(managed_projects()))


def managed_documents():
    return select(Document.id).where(Document.assistant_id.in_(managed_assistants()))


def enforce_project(request, db, project):
    if not external_workspace(db, project.organization_id):
        return
    suffix = request.url.path.removeprefix(f"/v1/projects/{project.id}")
    # Fail closed for new project endpoints. Keep account/team access, privacy
    # rights, runtime metadata and explicit legacy migration reads only.
    allowed = (
        (request.method, suffix)
        in {
            ("GET", "/runtime"),
            ("PUT", "/runtime"),
            ("GET", "/assistants"),
            ("GET", "/members"),
            ("POST", "/invitations"),
            ("GET", "/my-data"),
            ("DELETE", "/my-data"),
            ("GET", "/runtime/legacy-sources"),
            ("GET", "/runtime/legacy-profiles"),
        }
        or (request.method == "DELETE" and re.fullmatch(r"/members/[^/]+", suffix))
        or (
            request.method in {"GET", "DELETE"}
            and re.fullmatch(r"/runtime/legacy-sources/[^/]+", suffix)
        )
        or (request.method == "GET" and re.fullmatch(r"/runtime/legacy-profiles/[^/]+", suffix))
    )
    if not allowed:
        raise HTTPException(403, "USER_RUNTIME_REQUIRED")


def enforce_assistant(db, project):
    if external_workspace(db, project.organization_id):
        raise HTTPException(403, "USER_RUNTIME_REQUIRED")


def public_account_policy(db, user_id):
    return bool(
        db.get(PublicAccount, user_id)
        or db.get(RuntimeRestrictedAccount, user_id)
        or db.scalar(
            select(PublicWorkspace.organization_id)
            .join(Membership, Membership.organization_id == PublicWorkspace.organization_id)
            .where(Membership.user_id == user_id)
            .limit(1)
        )
    )
