"""Additive schema revisions. These revisions add tables; future alterations need explicit DDL."""

from sqlalchemy import inspect, text

from .database import Base, connect, environment_database_url, is_supabase_database

SCHEMA_VERSION = 21


def protect_supabase_tables(conn):
    """The application API owns authorization; browser Data API access is denied."""
    quote = conn.dialect.identifier_preparer.quote
    for name in [*Base.metadata.tables, "schema_version"]:
        table = "public." + quote(name)
        conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
        conn.execute(text(f"REVOKE ALL ON TABLE {table} FROM PUBLIC, anon, authenticated"))


def migrate(url):
    engine, _ = connect(url)
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            # Transaction-scoped: safe with pooled connections and overlapping deployments.
            conn.execute(text("SELECT pg_advisory_xact_lock(1430340432, 1)"))
        conn.execute(
            text("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY)")
        )
        version = conn.execute(text("SELECT MAX(version) FROM schema_version")).scalar()
        if version is not None and version not in range(1, SCHEMA_VERSION + 1):
            raise RuntimeError("Unsupported schema version")
        if (version or 0) < SCHEMA_VERSION:
            Base.metadata.create_all(conn)
            if version == 8:
                conn.execute(
                    text(
                        "ALTER TABLE assistant_integrations ADD COLUMN support_enabled BOOLEAN NOT NULL DEFAULT FALSE"
                    )
                )
                conn.execute(
                    text(
                        "ALTER TABLE assistant_integrations ADD COLUMN bookings_enabled BOOLEAN NOT NULL DEFAULT FALSE"
                    )
                )
            if (version or 0) < 11:
                for statement in (
                    "CREATE INDEX IF NOT EXISTS ix_documents_assistant_status ON documents (assistant_id, status)",
                    "CREATE INDEX IF NOT EXISTS ix_chunks_document_ordinal ON chunks (document_id, ordinal)",
                    "CREATE INDEX IF NOT EXISTS ix_jobs_claim ON jobs (state, attempts, lease_until)",
                ):
                    conn.execute(text(statement))
            if (version or 0) < 13:
                # Preserve provenance for existing local members whose memberships
                # are exclusively public; do not downgrade explicitly trusted owners.
                conn.execute(
                    text("""
                    INSERT INTO runtime_restricted_accounts (user_id)
                    SELECT DISTINCT m.user_id FROM memberships m
                    JOIN public_workspaces p ON p.organization_id = m.organization_id
                    WHERE NOT EXISTS (
                        SELECT 1 FROM memberships other
                        WHERE other.user_id = m.user_id AND NOT EXISTS (
                            SELECT 1 FROM public_workspaces q WHERE q.organization_id = other.organization_id
                        )
                    )
                    ON CONFLICT (user_id) DO NOTHING
                """)
                )
            if (version or 0) < 18 and "tokenizer_version" not in {
                column["name"] for column in inspect(conn).get_columns("chunk_lexical")
            }:
                conn.execute(
                    text(
                        "ALTER TABLE chunk_lexical ADD COLUMN tokenizer_version INTEGER NOT NULL DEFAULT 1"
                    )
                )
            if (version or 0) < 21 and "payload_id" not in {
                column["name"] for column in inspect(conn).get_columns("embeddings")
            }:
                conn.execute(
                    text(
                        "ALTER TABLE embeddings ADD COLUMN payload_id VARCHAR(64) "
                        "REFERENCES embedding_payloads(id)"
                    )
                )
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_embeddings_payload_id ON embeddings (payload_id)"
                    )
                )
            for revision in range((version or 0) + 1, SCHEMA_VERSION + 1):
                conn.execute(
                    text("INSERT INTO schema_version VALUES (:version)"), {"version": revision}
                )
        if is_supabase_database(url):
            protect_supabase_tables(conn)
    engine.dispose()


if __name__ == "__main__":
    migrate(environment_database_url())
