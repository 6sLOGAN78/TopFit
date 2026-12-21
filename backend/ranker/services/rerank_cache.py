"""Owner-bound cache of validated integer relevance values."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


@dataclass(frozen=True)
class PostgresRerankCache:
    engine: AsyncEngine

    async def get_many(self, owner: UUID, keys: dict[int, str]) -> dict[int, int]:
        if not keys:
            return {}
        async with self.engine.connect() as conn:
            rows = await conn.execute(
                text("""
                SELECT job_id, relevance FROM rerank_cache
                JOIN unnest(CAST(:ids AS bigint[]), CAST(:keys AS text[]))
                  AS requested(job_id,cache_key) USING(job_id,cache_key)
                WHERE user_id=:owner AND expires_at>now()
            """),
                {"owner": owner, "ids": list(keys), "keys": list(keys.values())},
            )
            return {r.job_id: r.relevance for r in rows}

    async def put_many(self, owner: UUID, keys: dict[int, str], scores: dict[int, int]) -> None:
        if not scores:
            return
        async with self.engine.begin() as conn:
            await conn.execute(
                text("""
                INSERT INTO rerank_cache(user_id,job_id,cache_key,relevance,expires_at)
                SELECT id,:job,:key,:score,now()+interval '7 days' FROM users WHERE id=:owner
                ON CONFLICT(user_id,job_id,cache_key) DO UPDATE SET
                    relevance=excluded.relevance, expires_at=excluded.expires_at
            """),
                [
                    {"owner": owner, "job": job, "key": keys[job], "score": score}
                    for job, score in scores.items()
                ],
            )
