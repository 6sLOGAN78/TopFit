"""Owner-scoped memory list and delete."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.api.auth import require_user
from ranker.search.models import ErrorResponse
from ranker.services import memory
from ranker.services.interactions import MAX_ID
from ranker.services.memory import MemoryView

router = APIRouter(prefix="/memory", tags=["memory"], responses={401: {"model": ErrorResponse}})
Owner = Annotated[UUID, Depends(require_user)]
_PRIVATE = {"Cache-Control": "private, no-store"}


@router.get("")
async def list_memories(request: Request, response: Response, user: Owner) -> list[MemoryView]:
    response.headers.update(_PRIVATE)
    engine: AsyncEngine = request.app.state.engine
    async with engine.connect() as conn:
        return await memory.list_memories(conn, user)


@router.delete(
    "/{memory_id}",
    status_code=204,
    responses={403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def delete_memory(
    request: Request, user: Owner, memory_id: Annotated[int, Path(gt=0, le=MAX_ID)]
) -> Response:
    engine: AsyncEngine = request.app.state.engine
    async with engine.begin() as conn:
        deleted = await memory.delete_memory(conn, user, memory_id)
    if not deleted:
        raise HTTPException(404, "Memory not found", headers=_PRIVATE)
    return Response(status_code=204, headers=_PRIVATE)
