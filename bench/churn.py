"""Write to a bench database the way ingest does, for a set time, then stop (OPS-09).

Every batch is one transaction with the store functions of the real pipeline: 300 jobs, most of them
"seen again" and some with changed content. The changed ones are then embedded again. Each write
changes ``search_generation``, which drops the API's in-memory index until it is rebuilt.

Refuses, before connecting, any database whose name does not end in ``_bench`` (exit code 3) and any
host that is not local (exit code 4).
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
from datetime import UTC, datetime

from sqlalchemy.engine import make_url

LOCAL_HOSTS = {"127.0.0.1", "localhost", "db"}


def check_dsn(dsn: str) -> None:
    url = make_url(dsn)
    if not (url.database or "").endswith("_bench"):
        sys.stderr.write("refused: the database name must end with _bench\n")
        raise SystemExit(3)
    # A query string can name another host (?host=...), and libpq reads some from the environment.
    if url.host not in LOCAL_HOSTS or url.query:
        sys.stderr.write("refused: host must be local (127.0.0.1, localhost or db), no options\n")
        raise SystemExit(4)
    for name in ("PGHOSTADDR", "PGSERVICE"):
        os.environ.pop(name, None)


async def churn(dsn: str, seconds: float, every: float, updated: int, start_at: float) -> dict:
    # Imported here so that a refused address never needs the application.
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from ranker.embeddings.embedder import FastEmbedEmbedder
    from ranker.embeddings.service import embed_missing
    from ranker.ingest import store
    from ranker.ingest.normalize.job import NormalizedJob
    from ranker.settings import Settings

    model = Settings.model_fields["embed_model"].default
    embedder = FastEmbedEmbedder(model, 2)
    embedder.embed(["warm up"])  # the model must not load inside the measured window
    engine = create_async_engine(dsn, pool_size=2, hide_parameters=True)
    ids_sql = text(
        "SELECT id, source, source_job_id FROM jobs WHERE status = 'active' AND id > :after "
        "ORDER BY id LIMIT :n"
    )
    rows_sql = text(
        "SELECT j.*, c.name AS company_name, c.normalized_name AS company_normalized, "
        "c.is_placeholder AS company_is_placeholder "
        "FROM jobs j JOIN companies c ON c.id = j.company_id WHERE j.id = ANY(:ids)"
    )
    out = {"batches": 0, "touched": 0, "updated": 0, "embedded": 0, "slowest_batch_s": 0.0}
    try:
        async with engine.connect() as conn:
            source = await conn.scalar(text("SELECT source FROM jobs ORDER BY id LIMIT 1"))
        await asyncio.sleep(max(0.0, start_at - time.time()))
        out["started"] = datetime.now(UTC).isoformat()
        begin, after = time.monotonic(), 0
        async with engine.begin() as conn:
            run_id = await store.create_run(conn, source, "incremental", datetime.now(UTC))
        while time.monotonic() - begin < seconds:
            tick = time.monotonic()
            now = datetime.now(UTC)
            async with engine.begin() as conn:
                batch = (await conn.execute(ids_sql, {"after": after, "n": store.BATCH_SIZE})).all()
                if not batch:
                    after = 0
                    continue
                after = batch[-1].id
                changed, same = batch[:updated], batch[updated:]
                out["touched"] += await store.touch_unchanged(
                    conn, run_id, source, [r.source_job_id for r in same], now
                )
                jobs = []
                for row in (
                    await conn.execute(rows_sql, {"ids": [r.id for r in changed]})
                ).mappings():
                    key = f"{row['source_job_id']}:{run_id}:{out['batches']}"
                    fields = {k: row[k] for k in NormalizedJob.model_fields}
                    fields["source_scope"] = fields["source_scope"] or ""
                    fields["content_hash"] = hashlib.sha256(key.encode()).hexdigest()
                    jobs.append(NormalizedJob.model_validate(fields))
                companies = await store.upsert_companies(
                    conn,
                    [
                        (j.company_name, j.company_normalized, j.company_is_placeholder)
                        for j in jobs
                    ],
                )
                out["updated"] += (await store.upsert_jobs(conn, run_id, jobs, companies, now))[1]
            out["embedded"] += await embed_missing(engine, embedder, model)
            out["batches"] += 1
            spent = time.monotonic() - tick
            out["slowest_batch_s"] = round(max(out["slowest_batch_s"], spent), 2)
            left = seconds - (time.monotonic() - begin)
            await asyncio.sleep(max(0.0, min(every - spent, left)))
        out["stopped"] = datetime.now(UTC).isoformat()
    finally:
        await engine.dispose()
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("--dsn", required=True, help="bench database on this machine")
    p.add_argument("--seconds", type=float, default=120)
    p.add_argument("--every", type=float, default=5, help="seconds between batches of 300")
    p.add_argument("--updated", type=int, default=30, help="changed jobs in each batch")
    p.add_argument("--start-at", type=float, default=0, help="Unix time of the first write")
    args = p.parse_args()
    check_dsn(args.dsn)
    print(
        json.dumps(
            asyncio.run(churn(args.dsn, args.seconds, args.every, args.updated, args.start_at))
        )
    )


if __name__ == "__main__":
    main()
