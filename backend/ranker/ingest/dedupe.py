"""Cross-source duplicate grouping (D-18, ING-10). Exact keys only: no fuzzy merging.

``dedupe_key`` already holds normalised company + title (seniority kept) + city/remote, so
grouping is simply by that key across ALL sources. The canonical row is the newest posted,
then longest description, then highest id, except that ``LAST_RESORT_SOURCES`` only win when
no other source lists the job. Nothing is deleted; non-canonical rows only point
at the canonical one, and the canonical row lists every source of its active group.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ranker.ingest.hashing import dedupe_key, place_key

# An employer's own listing is a better place to apply than a forum comment about the job.
LAST_RESORT_SOURCES = ("hn",)

SWEEP_PAGE = 1000  # active rows read per query
SWEEP_BATCH = 500  # stale keys rewritten per statement

_GROUPED = """
    SELECT id, source, dedupe_key,
           first_value(id) OVER (
               PARTITION BY dedupe_key
               ORDER BY source = ANY(CAST(:last_resort AS text[])),
                        posted_at DESC NULLS LAST, length(description_clean) DESC, id DESC
           ) AS canon
    FROM jobs
    WHERE status = 'active' AND dedupe_key = ANY(CAST(:keys AS text[]))
"""


@dataclass
class DedupeStats:
    changed: int
    duplicates: int


async def recompute_dedupe(conn: AsyncConnection, keys: Sequence[str]) -> DedupeStats:
    unique = sorted(set(keys))
    if not unique:
        return DedupeStats(0, 0)
    params = {"keys": unique}
    grouped = {"keys": unique, "last_resort": list(LAST_RESORT_SOURCES)}
    changed = 0
    # Rows that are no longer active carry no group state.
    cleared = await conn.execute(
        text(
            "UPDATE jobs SET canonical_job_id = NULL, group_sources = '{}' "
            "WHERE status <> 'active' AND dedupe_key = ANY(CAST(:keys AS text[])) "
            "AND (canonical_job_id IS NOT NULL OR group_sources <> '{}')"
        ),
        params,
    )
    changed += int(cleared.rowcount)  # pyright: ignore[reportAttributeAccessIssue]
    pointers = await conn.execute(
        text(
            f"""
            UPDATE jobs j SET canonical_job_id = NULLIF(c.canon, j.id)
            FROM ({_GROUPED}) c
            WHERE j.id = c.id AND j.canonical_job_id IS DISTINCT FROM NULLIF(c.canon, j.id)
            """  # noqa: S608 - module constant only
        ),
        grouped,
    )
    changed += int(pointers.rowcount)  # pyright: ignore[reportAttributeAccessIssue]
    sources = await conn.execute(
        text(
            f"""
            WITH a AS ({_GROUPED}),
            g AS (
                SELECT canon, array_agg(DISTINCT source ORDER BY source) AS srcs
                FROM a GROUP BY canon
            )
            UPDATE jobs j SET group_sources =
                CASE WHEN a.id = a.canon THEN g.srcs ELSE CAST('{{}}' AS text[]) END
            FROM a JOIN g ON g.canon = a.canon
            WHERE j.id = a.id AND j.group_sources IS DISTINCT FROM
                CASE WHEN a.id = a.canon THEN g.srcs ELSE CAST('{{}}' AS text[]) END
            """  # noqa: S608 - module constant only
        ),
        grouped,
    )
    changed += int(sources.rowcount)  # pyright: ignore[reportAttributeAccessIssue]
    dup = (
        await conn.execute(
            text(
                "SELECT count(*) FROM jobs WHERE status = 'active' "
                "AND canonical_job_id IS NOT NULL "
                "AND dedupe_key = ANY(CAST(:keys AS text[]))"
            ),
            params,
        )
    ).scalar_one()
    return DedupeStats(changed, int(dup))


@dataclass(frozen=True)
class _StaleKey:
    job_id: int
    old: str
    expected: str


async def _find_problems(conn: AsyncConnection) -> tuple[list[_StaleKey], list[str]]:
    """Rows whose stored key is out of date, and keys without exactly one visible job.

    SELECTs only. Rows without a company cannot have their key rebuilt, so they keep it.
    """
    stale: list[_StaleKey] = []
    last_id = 0
    while True:
        rows = (
            await conn.execute(
                text(
                    "SELECT j.id, c.normalized_name, j.title, j.seniority, "
                    "j.city, j.remote_type, j.remote_eligibility, j.dedupe_key "
                    "FROM jobs j LEFT JOIN companies c ON c.id = j.company_id "
                    "WHERE j.status = 'active' AND j.id > :last ORDER BY j.id LIMIT :n"
                ),
                {"last": last_id, "n": SWEEP_PAGE},
            )
        ).all()
        if not rows:
            break
        last_id = int(rows[-1][0])
        for job_id, company, title, seniority, city, mode, eligibility, stored in rows:
            if company is None or str(stored).startswith("purged:"):
                continue
            place = place_key(city, str(mode), str(eligibility))
            expected = dedupe_key(str(company), str(title), str(seniority), place)
            if expected != stored:
                stale.append(_StaleKey(int(job_id), str(stored), expected))
    # 0 visible jobs: every duplicate is hidden. 2 or more: the group was never merged.
    broken = await conn.execute(
        text(
            "SELECT dedupe_key FROM jobs WHERE status = 'active' GROUP BY dedupe_key "
            "HAVING count(*) FILTER (WHERE canonical_job_id IS NULL) <> 1"
        )
    )
    return stale, [str(r[0]) for r in broken]


async def sweep_dedupe(engine: AsyncEngine) -> DedupeStats:
    """Daily repair of stale keys and broken groups.

    Any write to ``jobs`` drops the in-memory search projection (migration 0008), even one that
    matches no row, so a clean index is left completely untouched.
    """
    async with engine.connect() as conn:
        stale, broken = await _find_problems(conn)
    if not stale and not broken:
        return DedupeStats(0, 0)
    rekeyed = 0
    async with engine.begin() as conn:
        for start in range(0, len(stale), SWEEP_BATCH):
            batch = stale[start : start + SWEEP_BATCH]
            result = await conn.execute(
                text(
                    # The old key must still be there: a concurrent ingest always wins.
                    "UPDATE jobs j SET dedupe_key = v.expected_key "
                    "FROM unnest(CAST(:ids AS bigint[]), CAST(:old AS text[]), "
                    "CAST(:expected AS text[])) AS v(id, old_key, expected_key) "
                    "WHERE j.id = v.id AND j.dedupe_key = v.old_key"
                ),
                {
                    "ids": [s.job_id for s in batch],
                    "old": [s.old for s in batch],
                    "expected": [s.expected for s in batch],
                },
            )
            rekeyed += int(result.rowcount)  # pyright: ignore[reportAttributeAccessIssue]
        keys = {*broken, *(s.old for s in stale), *(s.expected for s in stale)}
        stats = await recompute_dedupe(conn, sorted(keys))
    return DedupeStats(rekeyed + stats.changed, stats.duplicates)
