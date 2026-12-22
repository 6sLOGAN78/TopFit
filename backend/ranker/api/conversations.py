"""Owner-scoped conversation list, detail and delete."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.api.auth import require_user
from ranker.search.models import ErrorResponse
from ranker.services import conversations
from ranker.services.conversations import ConversationDetail, ConversationSummary

router = APIRouter(
    prefix="/conversations",
    tags=["conversations"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
Owner = Annotated[UUID, Depends(require_user)]
_PRIVATE = {"Cache-Control": "private, no-store"}


@router.get("")
async def list_conversations(
    request: Request, response: Response, user: Owner
) -> list[ConversationSummary]:
    response.headers.update(_PRIVATE)
    engine: AsyncEngine = request.app.state.engine
    async with engine.connect() as conn:
        return await conversations.list_conversations(conn, user)


@router.get("/{conversation_id}")
async def get_conversation(
    request: Request, response: Response, user: Owner, conversation_id: UUID
) -> ConversationDetail:
    response.headers.update(_PRIVATE)
    engine: AsyncEngine = request.app.state.engine
    async with engine.connect() as conn:
        detail = await conversations.get_detail(conn, user, conversation_id)
    if detail is None:
        raise HTTPException(404, "Conversation not found", headers=_PRIVATE)
    return detail


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(request: Request, user: Owner, conversation_id: UUID) -> Response:
    engine: AsyncEngine = request.app.state.engine
    async with engine.begin() as conn:
        deleted = await conversations.delete_conversation(conn, user, conversation_id)
    if not deleted:
        raise HTTPException(404, "Conversation not found", headers=_PRIVATE)
    return Response(status_code=204, headers=_PRIVATE)
