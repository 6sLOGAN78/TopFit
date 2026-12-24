"""Erase private rows under the same lock that admits new LLM reservations."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.llm.client import BUDGET_LOCK_KEY

# The schema-inventory test walks foreign keys, owner columns and JSON stores.
# Preferences and resume text live on user_profiles. Saved jobs live in job_state.
OWNED_TABLES = frozenset(
    {
        "users",
        "sessions",
        "user_profiles",
        "interactions",
        "job_impressions",
        "job_state",
        "rerank_cache",
        "tasks",
        "search_logs",
        "llm_calls",
        "conversations",
        "messages",
        "user_memories",
        "memory_effects",
        "memory_source_guards",
    }
)

# DELETE ... RETURNING captures either a settled charge or its still-pending
# reservation. Late settlements update by row ID only and cannot reinsert data.
_TRANSFER = text("""
    WITH removed AS (
        DELETE FROM llm_calls WHERE user_id=:id RETURNING created_at,cost_usd
    )
    INSERT INTO llm_monthly_spend(month_start,cost_usd)
    SELECT date_trunc('month',created_at AT TIME ZONE 'UTC')::date, sum(cost_usd)
    FROM removed GROUP BY 1
    ON CONFLICT(month_start) DO UPDATE
    SET cost_usd=llm_monthly_spend.cost_usd + excluded.cost_usd
""")


async def erase(engine: AsyncEngine, user_id: UUID, guest_id: UUID) -> bool:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": BUDGET_LOCK_KEY})
        owner = {"id": user_id}
        if not await conn.scalar(text("SELECT id FROM users WHERE id=:id FOR UPDATE"), owner):
            return False
        aliases = set(
            (
                await conn.execute(
                    text("""
            SELECT guest_id FROM search_logs WHERE user_id=:id AND guest_id IS NOT NULL
        """),
                    owner,
                )
            ).scalars()
        )
        aliases.update((user_id, guest_id))
        sessions = (
            (await conn.execute(text("SELECT id FROM sessions WHERE user_id=:id"), owner))
            .scalars()
            .all()
        )
        await conn.execute(_TRANSFER, owner)
        # Prior to account support, tasks could carry IDs only in nested payloads.
        await conn.execute(
            text("""
            DELETE FROM tasks WHERE user_id=:id OR (user_id IS NULL AND EXISTS (
                SELECT 1 FROM unnest(CAST(:keys AS text[])) AS key
                WHERE strpos(payload::text,key)>0 OR strpos(dedupe_key,key)>0
            ))
        """),
            {**owner, "keys": [str(k) for k in (*aliases, *sessions)]},
        )
        await conn.execute(
            text("""
            DELETE FROM search_logs WHERE user_id=:id
            OR (user_id IS NULL AND guest_id=ANY(CAST(:aliases AS uuid[])))
        """),
            {**owner, "aliases": list(aliases)},
        )
        # Leave independent IP throttles intact.
        await conn.execute(
            text("""
            DELETE FROM rate_limit_counters WHERE bucket=ANY(CAST(:buckets AS text[]))
        """),
            {
                "buckets": [f"search:g:{gid}" for gid in aliases]
                + [f"chat:g:{user_id}", f"chat:u:{user_id}", f"imp:u:{user_id}"]
                + [f"search:u:{user_id}"]
            },
        )
        # Cascades cover sessions, profiles, interactions, job_state, and rerank_cache.
        # Impressions went with their search logs.
        await conn.execute(text("DELETE FROM users WHERE id=:id"), owner)
        return True
