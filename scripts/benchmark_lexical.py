"""Repeatable local SQLite keyword-search microbenchmark; no production claims."""

from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from platform_api.database import Assistant, Base, Chunk, Document, Organization, Project, connect
from platform_api.knowledge import retrieve
from platform_api.lexical import index_chunks
from sqlalchemy import select


def main():
    with TemporaryDirectory() as folder:
        engine, sessions = connect(f"sqlite:///{folder}/bench.db")
        try:
            Base.metadata.create_all(engine)
            with sessions.begin() as db:
                db.add(Organization(id="org", name="Benchmark"))
                db.flush()
                db.add(Project(id="project", organization_id="org", name="Benchmark"))
                db.flush()
                db.add(
                    Assistant(
                        id="bot", project_id="project", name="Benchmark", welcome_message="Hi"
                    )
                )
                db.flush()
                for i in range(25):
                    doc = Document(
                        assistant_id="bot",
                        title=f"Source {i}",
                        content_hash=f"h{i}",
                        content=b"benchmark",
                        kind="txt",
                        status="ready",
                    )
                    db.add(doc)
                    db.flush()
                    for j in range(40):
                        words = " ".join(f"topic{(i * 40 + j + k) % 500}" for k in range(65))
                        suffix = " bicycle warranty repair appointment" if j == 0 else ""
                        db.add(Chunk(document_id=doc.id, ordinal=j, page=1, text=words + suffix))

            def measure():
                times = []
                result = None
                for _ in range(8):
                    with sessions() as db:
                        start = perf_counter()
                        result = retrieve(db, "bot", "bicycle warranty")
                        times.append((perf_counter() - start) * 1000)
                return median(times[1:]), result

            legacy, first = measure()
            with sessions.begin() as db:
                chunks = list(db.scalars(select(Chunk)))
                for offset in range(0, len(chunks), 32):
                    index_chunks(db, chunks[offset : offset + 32])
            indexed, second = measure()
            assert first == second, "Ranking diverged from legacy fallback"
            # For this exact query and fixture: each of 25 matching chunks has
            # two postings. Old indexed ranking loaded 1000 lengths + 50 postings.
            # New indexed ranking returns one aggregate + up to twenty scores.
            print(
                "Ranking-stage result rows: 1050 previously, <=21 now (98% fewer); excludes identical final hydration."
            )
            print(
                f"1000 synthetic chunks, 7 warm runs, unindexed median {legacy:.2f}ms; "
                f"indexed median {indexed:.2f}ms; equivalent results; speedup {legacy / indexed:.2f}x"
            )
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
