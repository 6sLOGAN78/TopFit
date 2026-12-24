"""Admin endpoints. Starting an import needs the token (scripts); reading the numbers needs a
signed-in user with the admin role (the dashboard)."""

import hmac
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BeforeValidator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.ingest.sources import registered_sources
from ranker.search.models import ErrorResponse
from ranker.services import admin_stats, sessions
from ranker.settings import Settings
from ranker.tasks.queue import enqueue

log = structlog.get_logger("ranker.api.admin")

router = APIRouter(prefix="/admin", tags=["admin"])


async def require_admin(
    request: Request, x_admin_token: Annotated[str | None, Header()] = None
) -> None:
    settings: Settings = request.app.state.settings
    secret = settings.admin_token.get_secret_value() if settings.admin_token else ""
    if not secret:
        raise HTTPException(status_code=404)  # endpoint invisible when unset
    if x_admin_token is None or not hmac.compare_digest(x_admin_token.encode(), secret.encode()):
        raise HTTPException(status_code=401, detail="unauthorized")


# A query value is text, and Literal does not turn "28" into 28.
type Window = Annotated[Literal[7, 28], BeforeValidator(int)]


async def require_admin_session(request: Request) -> None:
    """Everyone else gets the answer for an unknown address, so the page gives nothing away."""
    session = await sessions.current(request)
    if session is not None:
        async with request.app.state.engine.connect() as conn:
            role = await conn.scalar(
                text("SELECT role FROM users WHERE id=:id"), {"id": session.user_id}
            )
        if role == "admin":
            return
    raise HTTPException(status_code=404)


@router.get(
    "/stats",
    dependencies=[Depends(require_admin_session)],
    responses={404: {"model": ErrorResponse}},
)
async def get_stats(
    request: Request, response: Response, days: Window = 7
) -> admin_stats.AdminStats:
    """Totals for the dashboard. No user, email, query or error text."""
    response.headers["Cache-Control"] = "no-store"
    return await admin_stats.stats(request.app.state.engine, request.app.state.settings, days)


@router.post(
    "/ingest/{source}",
    status_code=202,
    dependencies=[Depends(require_admin)],
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
async def trigger_ingest(
    request: Request, source: str, mode: Literal["incremental", "backfill"] = "incremental"
) -> dict[str, int]:
    if source not in registered_sources():
        raise HTTPException(status_code=404, detail="unknown_source")
    engine: AsyncEngine = request.app.state.engine
    task_id = await enqueue(
        engine, "ingest", {"source": source, "mode": mode}, dedupe_key=f"ingest:{source}"
    )
    if task_id is None:
        raise HTTPException(status_code=409, detail="already_pending")
    log.info("admin_ingest_enqueued", source=source, task_id=task_id)
    return {"task_id": task_id}
