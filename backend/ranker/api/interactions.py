"""Private saved jobs and interaction history."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.api.auth import require_user
from ranker.search.models import ErrorResponse, JobResult
from ranker.search.ratelimit import rate_limit_impressions
from ranker.search.service import _job_result  # pyright: ignore[reportPrivateUsage]
from ranker.services.impressions import record_impressions
from ranker.services.interactions import MAX_ID, Interaction, MissingTarget, record

router = APIRouter(
    tags=["feedback"], responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}}
)
Owner = Annotated[UUID, Depends(require_user)]
_PRIVATE = {"Cache-Control": "no-store"}


class SavedJob(JobResult):
    saved_at: datetime
    closed: bool


class SavedPage(BaseModel):
    items: list[SavedJob]
    next_cursor: int | None


@router.post("/interactions")
async def create_interaction(
    request: Request, response: Response, user: Owner, event: Interaction
) -> Interaction:
    response.headers.update(_PRIVATE)
    try:
        await record(request.app.state.engine, user, event)
    except MissingTarget:
        raise HTTPException(404, "unknown_target", headers=_PRIVATE) from None
    return event


class Impressions(BaseModel):
    """Jobs the user saw in one of their own lists. The server knows their positions."""

    model_config = ConfigDict(extra="forbid")
    search_log_id: UUID
    job_ids: list[Annotated[int, Field(gt=0, le=MAX_ID, strict=True)]] = Field(
        min_length=1, max_length=50
    )


@router.post(
    "/interactions/impressions", status_code=204, responses={429: {"model": ErrorResponse}}
)
async def create_impressions(
    request: Request, response: Response, user: Owner, seen: Impressions
) -> None:
    response.headers.update(_PRIVATE)
    await rate_limit_impressions(request, user)
    try:
        await record_impressions(request.app.state.engine, user, seen.search_log_id, seen.job_ids)
    except MissingTarget:
        raise HTTPException(404, "unknown_target", headers=_PRIVATE) from None


@router.get("/saved")
async def saved_jobs(
    request: Request,
    response: Response,
    user: Owner,
    cursor: Annotated[int | None, Query(gt=0, le=MAX_ID)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> SavedPage:
    response.headers.update(_PRIVATE)
    engine: AsyncEngine = request.app.state.engine
    params = {"owner": user, "cursor": cursor, "limit": limit + 1}
    async with engine.connect() as conn:
        if cursor is not None and not await conn.scalar(
            text("""
            SELECT id FROM interactions WHERE user_id=:owner AND id=:cursor AND action='save'
        """),
            params,
        ):
            raise HTTPException(404, "invalid_cursor", headers=_PRIVATE)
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
