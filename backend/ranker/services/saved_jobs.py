"""The user's saved jobs, newest first, for the saved page and the chat."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ranker.search.models import JobResult
from ranker.search.service import _job_result  # pyright: ignore[reportPrivateUsage]


class SavedJob(JobResult):
    saved_at: datetime
    closed: bool


class SavedPage(BaseModel):
    items: list[SavedJob]
    next_cursor: int | None


async def saved_page(
    conn: AsyncConnection, owner: UUID, *, cursor: int | None = None, limit: int = 20
) -> SavedPage:
    params = {"owner": owner, "cursor": cursor, "limit": limit + 1}
    rows = (
        (
            await conn.execute(
                text("""
        SELECT s.id AS cursor,i.created_at AS saved_at,j.status<>'active' AS closed,
            j.id,j.title,c.name AS company,j.source,j.url,j.city,j.cities,j.country_code,
            j.remote_type,j.remote_eligibility,j.onsite_days_per_week,j.seniority,
            j.employment_type,j.salary_min_inr_annual,j.salary_max_inr_annual,
            j.salary_is_estimate,j.skills,j.ghost_reasons,j.posted_at,
            j.first_seen_at,j.last_seen_at
        FROM job_state s JOIN interactions i ON i.id=s.id JOIN jobs j ON j.id=s.job_id
        LEFT JOIN companies c ON c.id=j.company_id
        WHERE s.user_id=:owner AND s.action='save'
          AND (CAST(:cursor AS bigint) IS NULL OR s.id<:cursor)
        ORDER BY s.id DESC LIMIT :limit
    """),
                params,
            )
        )
        .mappings()
        .all()
    )
    items = [
        SavedJob(**_job_result(r, []).model_dump(), saved_at=r["saved_at"], closed=r["closed"])
        for r in rows[:limit]
    ]
    return SavedPage(
        items=items, next_cursor=rows[limit - 1]["cursor"] if len(rows) > limit else None
    )
