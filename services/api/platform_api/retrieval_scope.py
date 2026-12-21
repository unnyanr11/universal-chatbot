"""Shared database-level visibility rules for lexical and semantic retrieval."""

import json

from sqlalchemy import select, tuple_

from .database import ArchivedDocument, AssistantSettings, AssistantVersion, Document


def visible_documents(db, statement, assistant_id, *, preview=False):
    statement = statement.where(Document.assistant_id == assistant_id, Document.status == "ready")
    settings = db.get(AssistantSettings, assistant_id)
    if settings and settings.published_version and not preview:
        version = db.scalar(
            select(AssistantVersion).where(
                AssistantVersion.assistant_id == assistant_id,
                AssistantVersion.number == settings.published_version,
            )
        )
        manifest = (
            [(item["id"], item["hash"]) for item in json.loads(version.configuration)["knowledge"]]
            if version
            else []
        )
        statement = statement.where(tuple_(Document.id, Document.content_hash).in_(manifest))
    else:
        statement = statement.where(Document.id.not_in(select(ArchivedDocument.document_id)))
    return statement
