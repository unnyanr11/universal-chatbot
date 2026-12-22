"""Optional customer-runtime pgvector HNSW index; never created during migration or requests."""

import argparse
import json
import logging
import math
import os

from sqlalchemy import Float, cast, literal, literal_column, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.types import UserDefinedType

from .database import Chunk, Document, Embedding, connect, environment_database_url
from .retrieval_scope import visible_documents

logger = logging.getLogger(__name__)
TOP_K = 20


def dimension(value):
    value = int(value)
    if not 1 <= value <= 2000:
        raise ValueError("HNSW vector dimensions must be in 1..2000")
    return value


def extension_schema(connection):
    return connection.scalar(
        text(
            "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n"
            " ON n.oid = e.extnamespace WHERE e.extname = 'vector'"
        )
    )


def index_name(dim):
    return f"uc_embeddings_hnsw_{dimension(dim)}"


def index_schema(connection, dim):
    """Only use a ready, valid HNSW index on the active embeddings table."""
    return connection.scalar(
        text(
            "SELECT ns.nspname FROM pg_index i"
            " JOIN pg_class idx ON idx.oid = i.indexrelid"
            " JOIN pg_am am ON am.oid = idx.relam"
            " CROSS JOIN pg_extension e"
            " JOIN pg_namespace ns ON ns.oid = e.extnamespace"
            " WHERE i.indrelid = to_regclass('embeddings')"
            " AND idx.relname = :name AND i.indisvalid AND i.indisready"
            " AND am.amname = 'hnsw' AND e.extname = 'vector'"
        ),
        {"name": index_name(dim)},
    )


def vector_expression(column, schema, dim):
    # The CASE guards mixed-size old embeddings even when the planner
    # rearranges filters. Schema comes from a quoted extension catalog value;
    # dimension is an integer checked against pgvector's HNSW bound.
    dim = dimension(dim)
    return (
        f"((CASE WHEN jsonb_array_length({column}::jsonb) = {dim}"
        f" THEN {column}::{schema}.vector({dim}) END)::{schema}.vector({dim}))"
    )


class VectorType(UserDefinedType):
    cache_ok = True

    def __init__(self, schema, dim):
        self.schema = schema
        self.dim = dimension(dim)

    def get_col_spec(self, **kw):
        return f"{self.schema}.vector({self.dim})"


def build_index(engine, dim):
    """Explicit operator action; concurrent build avoids a long write lock."""
    dim = dimension(dim)
    if engine.dialect.name != "postgresql":
        raise ValueError("PostgreSQL is required")
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        schema = extension_schema(conn)
        if not schema:
            raise RuntimeError("Install the pgvector extension on this customer database first")
        quote = engine.dialect.identifier_preparer.quote
        schema = quote(schema)
        expr = vector_expression("vector", schema, dim)
        name = quote(index_name(dim))
        conn.exec_driver_sql(
            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON embeddings"
            f" USING hnsw ({expr} {schema}.vector_cosine_ops)"
        )
        if not index_schema(conn, dim):
            raise RuntimeError("Index is not valid; inspect or drop it before retrying")
    return index_name(dim)


def hnsw_rank(db, assistant_id, model, vector, *, preview=False):
    """Return a full positive top-k or None to request bounded exact SQL fallback."""
    if db.bind.dialect.name != "postgresql" or not 1 <= len(vector) <= 2000:
        return None
    if not all(math.isfinite(value) for value in vector) or not any(vector):
        return None
    dim = len(vector)
    try:
        # Protect the caller transaction if extension/index configuration changes.
        with db.begin_nested():
            schema = index_schema(db, dim)
            if not schema:
                return None
            schema = db.bind.dialect.identifier_preparer.quote(schema)
            embedding = literal_column(vector_expression("embeddings.vector", schema, dim))
            query = cast(literal(json.dumps(vector)), VectorType(schema, dim))
            distance = embedding.op(f"OPERATOR({schema}.<=>)", return_type=Float)(query)
            db.execute(text("SELECT set_config('hnsw.ef_search', '100', true)"))
            statement = (
                visible_documents(
                    db,
                    select(Embedding.chunk_id, distance.label("distance"))
                    .join(Chunk, Embedding.chunk_id == Chunk.id)
                    .join(Document, Chunk.document_id == Document.id)
                    .where(Embedding.model == model, embedding.is_not(None)),
                    assistant_id,
                    preview=preview,
                )
                .order_by(distance)
                .limit(TOP_K)
            )
            rows = db.execute(statement).all()
            best = [
                {"chunk_id": row.chunk_id, "score": 1.0 - float(row.distance)}
                for row in rows
                if row.distance is not None and math.isfinite(row.distance) and row.distance < 1
            ]
            return best if len(best) == TOP_K else None
    except SQLAlchemyError:
        logger.warning("Optional vector index query unavailable; using exact SQL ranking")
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dimensions", required=True, type=dimension)
    parser.add_argument("--confirm-customer-runtime", action="store_true")
    args = parser.parse_args()
    if not args.confirm_customer_runtime or os.getenv("PLATFORM_MODE") == "control-plane":
        parser.error("Run only on a customer-owned runtime with --confirm-customer-runtime")
    engine, _ = connect(environment_database_url())
    try:
        print("Ready:", build_index(engine, args.dimensions))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
