"""Which jobs users saw in their own lists (UI-15). ``admin_stats`` builds the rates on it."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.services.interactions import MissingTarget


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
