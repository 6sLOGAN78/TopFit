"""Numbers for the admin dashboard: totals only (UI-14, EVAL-10, D-09 to D-13).

Activity of admins and testers is left out when the numbers are read, so a role set later also
removes what that person did before. All rates come from ``job_impressions``: of the (search,
job) pairs that people saw, how many did they open, save or skip.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ranker.llm.client import month_spend
from ranker.metrics import JOBS_SQL
from ranker.settings import Settings

type Role = Literal["user", "admin", "tester"]

MIN_SEEN = 20  # below this a percentage says nothing
LAUNCH_DAYS = 14
TARGET_USERS = 20
TARGET_INTERACTIONS = 100
IST = ZoneInfo("Asia/Kolkata")


class Rate(BaseModel):
    count: int
    seen: int
    rate: float | None = Field(description=f"Null when fewer than {MIN_SEEN} jobs were seen")


class Online(BaseModel):
    ctr_at_10: Rate
    save_rate: Rate
    skip_rate: Rate
    searches: int
    sessions: int = Field(description="A new session starts after 30 minutes without a search")
    searches_per_session: float | None


class Launch(BaseModel):
    first_day: date | None = Field(description="Null until the site is shared")
    last_day: date | None
    real_users: int
    target_users: int = TARGET_USERS
    interactions: int
    target_interactions: int = TARGET_INTERACTIONS


class LlmDay(BaseModel):
    day: date
    purpose: str
    calls: int
    cost_usd: float


class Llm(BaseModel):
    month_usd: float = Field(description="This UTC month, erased users included")
    month_limit_usd: float
    days: list[LlmDay] = Field(description="Days in IST. Leaves out users who erased their data")


class IndexRow(BaseModel):
    source: str
    status: str
    jobs: int


class RunRow(BaseModel):
    source: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    fetched: int
    inserted: int
    updated: int
    expired: int
    failed: int


class AdminStats(BaseModel):
    days: int
    launch: Launch
    online: Online
    llm: Llm
    index: list[IndexRow]
    runs: list[RunRow]


_SEEN_SQL = text("""
    SELECT count(*) AS seen,
        count(*) FILTER (WHERE top) AS seen_top,
        count(*) FILTER (WHERE top AND opened) AS opened_top,
        count(*) FILTER (WHERE saved) AS saved,
        count(*) FILTER (WHERE skipped) AS skipped
    FROM (
        SELECT i.position <= 10 AS top,
            EXISTS (SELECT 1 FROM interactions a WHERE a.search_log_id=i.search_log_id
                AND a.job_id=i.job_id AND a.action IN ('click','apply_click')) AS opened,
            EXISTS (SELECT 1 FROM interactions a WHERE a.search_log_id=i.search_log_id
                AND a.job_id=i.job_id AND a.action='save') AS saved,
            EXISTS (SELECT 1 FROM interactions a WHERE a.search_log_id=i.search_log_id
                AND a.job_id=i.job_id AND a.action='skip') AS skipped
        FROM job_impressions i JOIN users u ON u.id=i.user_id
        WHERE u.role='user' AND i.seen_at >= now()-make_interval(days => :days)
    ) pairs
""")

_SESSIONS_SQL = text("""
    SELECT count(*) AS searches, count(*) FILTER (WHERE first) AS sessions
    FROM (
        SELECT l.created_at - lag(l.created_at) OVER (PARTITION BY l.user_id ORDER BY l.created_at)
            <= interval '30 minutes' IS NOT TRUE AS first
        FROM search_logs l JOIN users u ON u.id=l.user_id
        WHERE u.role='user' AND l.surface='search'
            AND l.created_at >= now()-make_interval(days => :days)
    ) searches
""")

# Only a browser records these rows, so smoke tests and uptime checks are not users (D-11).
_LAUNCH_SQL = text("""
    WITH acts AS (
        SELECT i.user_id FROM interactions i JOIN users u ON u.id=i.user_id
        WHERE u.role='user' AND i.created_at >= :start AND i.created_at < :stop
    ), seen AS (
        SELECT i.user_id FROM job_impressions i JOIN users u ON u.id=i.user_id
        WHERE u.role='user' AND i.seen_at >= :start AND i.seen_at < :stop
    )
    SELECT (SELECT count(*) FROM acts) AS interactions,
        (SELECT count(*) FROM (SELECT user_id FROM acts UNION SELECT user_id FROM seen) people)
            AS real_users
""")

_LLM_SQL = text("""
    SELECT (created_at AT TIME ZONE 'Asia/Kolkata')::date AS day, purpose,
        count(*) AS calls, sum(cost_usd) AS cost_usd
    FROM llm_calls
    WHERE created_at >= now()-make_interval(days => :days)
        AND error IS DISTINCT FROM 'budget_exceeded'
    GROUP BY 1, 2 ORDER BY 1 DESC, 2
""")

# ``errors`` and ``notes`` stay out: they can quote a source's answer.
_RUNS_SQL = text("""
    SELECT source,status,started_at,finished_at,fetched,inserted,updated,expired,failed
    FROM ingest_runs ORDER BY started_at DESC LIMIT 20
""")


def _rate(count: int, seen: int) -> Rate:
    return Rate(count=count, seen=seen, rate=count / seen if seen >= MIN_SEEN else None)


async def online(conn: AsyncConnection, days: int) -> Online:
    seen = (await conn.execute(_SEEN_SQL, {"days": days})).one()
    searches, sessions = (await conn.execute(_SESSIONS_SQL, {"days": days})).one()
    return Online(
        ctr_at_10=_rate(seen.opened_top, seen.seen_top),
        save_rate=_rate(seen.saved, seen.seen),
        skip_rate=_rate(seen.skipped, seen.seen),
        searches=searches,
        sessions=sessions,
        searches_per_session=searches / sessions if sessions else None,
    )


async def launch(conn: AsyncConnection, first_day: date | None) -> Launch:
    """Real use in the 14 days from the day the site was shared. Later use does not count."""
    if first_day is None:
        return Launch(first_day=None, last_day=None, real_users=0, interactions=0)
    start = datetime.combine(first_day, time(), IST).astimezone(UTC)
    window = {"start": start, "stop": start + timedelta(days=LAUNCH_DAYS)}
    row = (await conn.execute(_LAUNCH_SQL, window)).one()
    return Launch(
        first_day=first_day,
        last_day=first_day + timedelta(days=LAUNCH_DAYS - 1),
        real_users=row.real_users,
        interactions=row.interactions,
    )


async def _rows(conn: AsyncConnection, sql: Any, **params: object) -> list[dict[str, Any]]:
    return [dict(row) for row in (await conn.execute(sql, params)).mappings()]


async def stats(engine: AsyncEngine, settings: Settings, days: int) -> AdminStats:
    async with engine.connect() as conn:
        # Counting must not slow down search.
        await conn.execute(text("SET LOCAL statement_timeout='5s'"))
        found = AdminStats(
            days=days,
            launch=await launch(conn, settings.launch_date),
            online=await online(conn, days),
            llm=Llm(
                month_usd=0,
                month_limit_usd=settings.llm_monthly_budget_usd,
                days=[LlmDay(**row) for row in await _rows(conn, _LLM_SQL, days=days)],
            ),
            index=[
                IndexRow(source=source, status=status, jobs=jobs)
                for source, status, jobs in await conn.execute(JOBS_SQL)
            ],
            runs=[RunRow(**row) for row in await _rows(conn, _RUNS_SQL)],
        )
    found.llm.month_usd = float(await month_spend(engine))
    return found
