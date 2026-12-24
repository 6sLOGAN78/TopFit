"""Private saved jobs and interaction history."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.api.auth import require_user
from ranker.search.models import ErrorResponse
from ranker.search.ratelimit import rate_limit_impressions
from ranker.services.impressions import record_impressions
from ranker.services.interactions import MAX_ID, Interaction, MissingTarget, record
from ranker.services.saved_jobs import SavedPage, saved_page

router = APIRouter(
    tags=["feedback"], responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}}
)
Owner = Annotated[UUID, Depends(require_user)]
_PRIVATE = {"Cache-Control": "no-store"}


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
    async with engine.connect() as conn:
        if cursor is not None and not await conn.scalar(
            text("""
            SELECT id FROM interactions WHERE user_id=:owner AND id=:cursor AND action='save'
        """),
            {"owner": user, "cursor": cursor},
        ):
            raise HTTPException(404, "invalid_cursor", headers=_PRIVATE)
        return await saved_page(conn, user, cursor=cursor, limit=limit)
