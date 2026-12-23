"""How much disk the search logs use, and what that means after 90 days (OPS-08).

``docs/operations/retention.md`` holds the measurements and the decision to add the guard below.
"""

import math
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

log = structlog.get_logger("ranker.services.log_budget")

GIB = 1024**3
RETENTION_DAYS = 90
# The rule, written before anything was measured (06-RESEARCH section 11): a size guard is needed
# only if 90 days of logs pass one of these. (searches a day, budget in bytes)
BUDGETS = (
    (1_000, GIB),  # normal use
    (300 * 24, 5 * GIB),  # one address at its limit of 300 searches an hour
)

# pg_column_size of one column gives its stored size, compressed and without fetching TOAST. Of a
# whole row it would unpack everything first. 28 bytes are the row header and its line pointer.
STORED_SQL = {
    "search_logs": """
        28 + coalesce(pg_column_size(id),0) + coalesce(pg_column_size(guest_id),0)
        + coalesce(pg_column_size(user_id),0) + coalesce(pg_column_size(surface),0)
        + coalesce(pg_column_size(query_text),0) + coalesce(pg_column_size(filters),0)
        + coalesce(pg_column_size(parse),0) + coalesce(pg_column_size(pipeline_version),0)
        + coalesce(pg_column_size(results),0) + coalesce(pg_column_size(ranked_ids),0)
        + coalesce(pg_column_size(set_aside),0) + coalesce(pg_column_size(lex_hits),0)
        + coalesce(pg_column_size(vec_hits),0) + coalesce(pg_column_size(degraded),0)
        + coalesce(pg_column_size(latency_ms),0) + coalesce(pg_column_size(created_at),0)
    """,
    "job_impressions": """
        28 + coalesce(pg_column_size(search_log_id),0) + coalesce(pg_column_size(job_id),0)
        + coalesce(pg_column_size(user_id),0) + coalesce(pg_column_size(position),0)
        + coalesce(pg_column_size(seen_at),0)
    """,
}
_KINDS = ("guest", "personal")
# Only personal searches store the reasons for every job.
_LOG_KINDS = text(f"""
    SELECT CASE WHEN results->0 ? 'evidence' THEN 'personal' ELSE 'guest' END AS kind,
        count(*) AS n, sum(size)::bigint AS total, avg(size)::float8 AS mean,
        percentile_cont(0.95) WITHIN GROUP (ORDER BY size) AS p95
    FROM (SELECT results, {STORED_SQL["search_logs"]} AS size FROM search_logs) l GROUP BY 1
""")  # noqa: S608 - only module constants are interpolated
_IMPRESSIONS = text(f"""
    SELECT count(*) AS n, sum(size)::bigint AS total, avg(size)::float8 AS mean,
        percentile_cont(0.95) WITHIN GROUP (ORDER BY size) AS p95
    FROM (SELECT {STORED_SQL["job_impressions"]} AS size FROM job_impressions) i
""")  # noqa: S608 - only module constants are interpolated
# The table size here includes its free space and visibility maps. TOAST includes its own index.
_SIZES = text("""
    SELECT pg_table_size(c.oid) - coalesce(pg_total_relation_size(nullif(c.reltoastrelid,0)),0),
        coalesce(pg_total_relation_size(nullif(c.reltoastrelid,0)),0),
        pg_indexes_size(c.oid), pg_total_relation_size(c.oid)
    FROM pg_class c WHERE c.oid = to_regclass(:name)
""")

LIVE_BUDGET_BYTES = GIB
# Cursors live for 24 hours, and a week keeps recent match reasons and seen jobs usable.
MIN_AGE_DAYS = 7
# Stored bytes to bytes on disk: a straight line through the measured guest and personal rows.
_LIVE = f"(1.05 * ({STORED_SQL['search_logs']}) + 600)"
LIVE_SQL = text(f"SELECT coalesce(sum({_LIVE}),0)::bigint FROM search_logs")  # noqa: S608
_DELETE_OLDEST = text(f"""
    DELETE FROM search_logs l USING (
        SELECT id AS old, sum({_LIVE}) OVER (ORDER BY created_at DESC,id DESC) AS up_to_here
        FROM search_logs
    ) s
    WHERE l.id = s.old AND s.up_to_here > :budget
      AND l.created_at < now() - make_interval(days => :floor)
""")  # noqa: S608 - only module constants are interpolated


def project(bytes_per_row: float, per_day: int, days: int) -> int:
    """Bytes on disk after ``days`` of ``per_day`` rows, rounded up."""
    return math.ceil(bytes_per_row * per_day * days)


def guard_needed(bytes_per_row: float) -> bool:
    """The written rule: over one of the budgets after 90 days. Exactly on budget is fine."""
    return any(
        project(bytes_per_row, per_day, RETENTION_DAYS) > limit for per_day, limit in BUDGETS
    )


def _kind(row: Any) -> dict[str, Any]:
    if row is None or not row.n:
        return {"rows": 0, "mean_bytes": None, "p95_bytes": None}
    return {"rows": row.n, "mean_bytes": round(row.mean, 1), "p95_bytes": round(row.p95, 1)}


async def _sizes(conn: AsyncConnection, name: str) -> dict[str, int]:
    row = (await conn.execute(_SIZES, {"name": name})).one()
    return dict(
        zip(
            ("table_bytes", "toast_bytes", "index_bytes", "total_bytes"), map(int, row), strict=True
        )
    )


async def measure_logs(conn: AsyncConnection) -> dict[str, Any]:
    """Rows, stored bytes per row, and size on disk with TOAST and indexes.

    ``overhead_per_row`` is what the files hold beyond the stored rows: indexes, page and TOAST
    headers, and free space. In a table with few rows it is mostly free space.
    """
    kinds = {r.kind: r for r in await conn.execute(_LOG_KINDS)}
    seen = (await conn.execute(_IMPRESSIONS)).one()
    report: dict[str, Any] = {}
    for name, rows, extra in (
        ("search_logs", list(kinds.values()), {k: _kind(kinds.get(k)) for k in _KINDS}),
        ("job_impressions", [seen], _kind(seen)),
    ):
        sizes = await _sizes(conn, name)
        n, stored = sum(r.n for r in rows), sum(r.total or 0 for r in rows)
        overhead = round((sizes["total_bytes"] - stored) / n, 1) if n else None
        report[name] = {**extra, "rows": n, "overhead_per_row": overhead, **sizes}
    return report


async def enforce_budget(conn: AsyncConnection, budget: int | None = None) -> int:
    """Delete the oldest logs until the rest fit the budget. Returns how many went.

    It adds up the rows that exist and never looks at the size of the files: a delete leaves free
    space inside them, so a guard that read their size would delete more every day.
    """
    budget = LIVE_BUDGET_BYTES if budget is None else budget
    if int(await conn.scalar(LIVE_SQL)) <= budget:
        return 0
    result = await conn.execute(_DELETE_OLDEST, {"budget": budget, "floor": MIN_AGE_DAYS})
    deleted = int(result.rowcount)  # pyright: ignore[reportAttributeAccessIssue]
    left = int(await conn.scalar(LIVE_SQL))
    if deleted:
        log.info("search_logs_trimmed", deleted=deleted, live_bytes=left, budget_bytes=budget)
    if left > budget:
        log.warning("search_logs_over_budget", live_bytes=left, budget_bytes=budget)
    return deleted


async def logs_report(conn: AsyncConnection, per_day: int) -> dict[str, Any]:
    report = await measure_logs(conn)
    logs = report["search_logs"]
    projection: dict[str, Any] = {"per_day": per_day, "days": RETENTION_DAYS}
    for kind in _KINDS:
        if (mean := logs[kind]["mean_bytes"]) is None:
            projection[kind] = None
            continue
        on_disk = round(mean + logs["overhead_per_row"], 1)
        projection[kind] = {
            "bytes_per_row": on_disk,
            "projected_bytes": project(on_disk, per_day, RETENTION_DAYS),
            "guard_needed": guard_needed(on_disk),
        }
    return {**report, "projection": projection}
