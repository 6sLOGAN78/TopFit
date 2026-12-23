"""Which jobs users saw in their own lists, and the click-through rate built on that (UI-15)."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.services.interactions import MissingTarget

# CTR@10: distinct opened (search, job) pairs in the top 10, divided by the pairs seen there.
# An open is a click on the job's title or on its original posting. NULL when nothing was seen.
CTR_AT_10_SQL = text("""
    SELECT (
        SELECT count(DISTINCT (search_log_id, job_id)) FROM interactions
        WHERE action IN ('click','apply_click') AND search_log_id IS NOT NULL AND position <= 10
    )::float8 / NULLIF((SELECT count(*) FROM job_impressions WHERE position <= 10), 0)
""")


async def record_impressions(
    engine: AsyncEngine, owner: UUID, search_log_id: UUID, job_ids: list[int]
) -> None:
    """Store each job once per search, at its stored rank. All of the batch counts, or none.

    A log that is unknown, someone else's, or without one of the jobs raises MissingTarget.
    """
    params = {"owner": owner, "log": search_log_id, "ids": job_ids}
    async with engine.begin() as conn:
        # The user before the log, in the order erase() locks them, or the two could deadlock.
        await conn.execute(text("SELECT 1 FROM users WHERE id=:owner FOR KEY SHARE"), params)
        if not await conn.scalar(
            text("""
            SELECT id FROM search_logs WHERE id=:log AND user_id=:owner
              AND ranked_ids @> CAST(:ids AS bigint[])
            FOR KEY SHARE
        """),
            params,
        ):
            raise MissingTarget
        # Sorted, so that two batches with the same jobs wait for each other in one order.
        await conn.execute(
            text("""
            INSERT INTO job_impressions(search_log_id,job_id,user_id,position)
            SELECT l.id,seen.job_id,l.user_id,array_position(l.ranked_ids,seen.job_id)
            FROM search_logs l
            CROSS JOIN (SELECT DISTINCT unnest(CAST(:ids AS bigint[])) AS job_id) seen
            WHERE l.id=:log ORDER BY seen.job_id
            ON CONFLICT DO NOTHING
        """),
            params,
        )
