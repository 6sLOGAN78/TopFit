"""GET /api/jobs/{job_id}: one job's page (UI-10). Registered after /jobs/search."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response

from ranker.api.auth import optional_user
from ranker.search.models import ErrorResponse
from ranker.search.ratelimit import rate_limit_job
from ranker.services.interactions import MAX_ID
from ranker.services.job_details import JobDetail, get_job_page

router = APIRouter(prefix="/jobs", tags=["jobs"])
_PRIVATE = {"Cache-Control": "private, no-store"}


@router.get(
    "/{job_id}",
    dependencies=[Depends(rate_limit_job)],
    responses={
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
async def get_job(
    request: Request,
    response: Response,
    job_id: Annotated[int, Path(gt=0, le=MAX_ID)],
    search_log_id: Annotated[
        UUID | None,
        Query(description="Your own search. An ID that is not yours is ignored."),
    ] = None,
) -> JobDetail:
    response.headers.update(_PRIVATE)
    state = request.app.state
    owner = await optional_user(request)
    detail = await get_job_page(
        state.engine, state.embedder, state.settings, job_id, owner, search_log_id
    )
    if detail is None:
        raise HTTPException(404, "unknown_job", headers=_PRIVATE)
    return detail
