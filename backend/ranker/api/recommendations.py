"""Authenticated, private feed using the shared search pipeline."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from ranker.api.auth import require_user
from ranker.search.models import ErrorResponse, SearchResponse
from ranker.search.ratelimit import rate_limit_search
from ranker.search.service import SearchRequest, search

router = APIRouter(tags=["recommendations"])


@router.get(
    "/recommendations",
    dependencies=[Depends(rate_limit_search)],
    responses={code: {"model": ErrorResponse} for code in (401, 409, 429)},
)
async def recommendations(
    request: Request,
    response: Response,
    cursor: Annotated[str | None, Query(max_length=300)] = None,
) -> SearchResponse:
    response.headers["Cache-Control"] = "private, no-store"
    state = request.app.state
    req = SearchRequest(
        q="",
        feed=True,
        auto_filters=False,
        cursor=cursor,
        user_id=await require_user(request),
        guest_id=getattr(request.state, "guest_id", None),
    )
    return await search(state.engine, state.embedder, state.gateway, state.settings, req)
