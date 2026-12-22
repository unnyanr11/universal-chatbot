"""Shared database-level visibility rules for lexical and semantic retrieval."""

from sqlalchemy import cast, func, or_, select, true, tuple_
from sqlalchemy.dialects.postgresql import JSONB

from .database import ArchivedDocument, AssistantSettings, AssistantVersion, Document


def visible_documents(db, statement, assistant_id, *, preview=False):
    statement = statement.where(Document.assistant_id == assistant_id, Document.status == "ready")
    draft = Document.id.not_in(select(ArchivedDocument.document_id))
    if preview:
        return statement.where(draft)
    # Compare immutable publication pairs inside the database. Do not transfer
    # the knowledge manifest to Python and send it back as thousands of binds.
    published = (
        select(AssistantSettings.published_version)
        .where(AssistantSettings.assistant_id == assistant_id)
        .scalar_subquery()
    )
    if db.bind.dialect.name == "postgresql":
        entries = func.jsonb_array_elements(
            cast(AssistantVersion.configuration, JSONB)["knowledge"]
        ).table_valued("value")
        value = cast(entries.c.value, JSONB)
        pairs = select(value["id"].astext, value["hash"].astext)
    else:
        entries = func.json_each(AssistantVersion.configuration, "$.knowledge").table_valued(
            "value"
        )
        pairs = select(
            func.json_extract(entries.c.value, "$.id"), func.json_extract(entries.c.value, "$.hash")
        )
    pairs = (
        pairs.select_from(AssistantVersion)
        .join(entries, true())
        .where(
            AssistantVersion.assistant_id == assistant_id,
            AssistantVersion.number == published,
        )
    )
    return statement.where(
        or_(
            (func.coalesce(published, 0) == 0) & draft,
            tuple_(Document.id, Document.content_hash).in_(pairs),
        )
    )
