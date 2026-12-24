"""POST /api/chat: one agent turn as native server-sent events (SPEC 11.4).

Everything that can refuse a request runs in a dependency, before the response starts, so a
refusal is an ordinary JSON error and leaves no message, spend row or provider request. No
database connection is held while the response streams.
"""

from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ranker.agent.events import AgentEvent, Done, Error, Jobs, Token, ToolStatus
from ranker.agent.loop import FULL, UNAVAILABLE, replay_turn, run_turn
from ranker.api.auth import require_user
from ranker.api.errors import ApiError
from ranker.search.models import JobResult
from ranker.search.ratelimit import check_chat_limit
from ranker.services import conversations
from ranker.settings import Settings

log = structlog.get_logger("ranker.api.chat")

router = APIRouter(tags=["chat"])

_FAILED = "Something went wrong. Please try again."


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    conversation_id: UUID | None = None
    turn_key: UUID

    @field_validator("message")
    @classmethod
    def _storable(cls, value: str) -> str:
        # Postgres cannot store NUL or a lone surrogate, and a blank turn is not a message.
        if not value.replace("\x00", "").strip():
            raise ValueError("message is blank")
        try:
            value.encode()
        except UnicodeEncodeError:
            raise ValueError("message is not valid text") from None
        return value


class TokenPayload(BaseModel):
    text: str


class ToolStatusPayload(BaseModel):
    tool: str
    state: Literal["running", "done", "error"]
    label: str


class JobsPayload(BaseModel):
    items: list[JobResult]
    closed_job_ids: list[int] = []
    compared_job_ids: list[int] = []


class DonePayload(BaseModel):
    conversation_id: UUID
    message_id: int
    degraded: bool


class ErrorPayload(BaseModel):
    code: Literal["llm_unavailable", "rate_limited", "internal", "conversation_full"]
    message: str


STREAM_MODELS: tuple[type[BaseModel], ...] = (
    TokenPayload,
    ToolStatusPayload,
    JobsPayload,
    DonePayload,
    ErrorPayload,
)


def _sse(event: AgentEvent) -> ServerSentEvent:
    match event:
        case Token(text):
            return ServerSentEvent(event="token", data=TokenPayload(text=text))
        case ToolStatus(tool, state, label):
            data = ToolStatusPayload(tool=tool, state=state, label=label)
            return ServerSentEvent(event="tool_status", data=data)
        case Jobs(items, closed, compared):
            jobs = JobsPayload(items=items, closed_job_ids=closed, compared_job_ids=compared)
            return ServerSentEvent(event="jobs", data=jobs)
        case Done(conversation_id, message_id, degraded):
            done = DonePayload(
                conversation_id=conversation_id, message_id=message_id, degraded=degraded
            )
            return ServerSentEvent(event="done", data=done)
        case Error(code, message):
            return ServerSentEvent(event="error", data=ErrorPayload(code=code, message=message))


@dataclass
class _Admitted:
    owner: UUID
    body: ChatRequest
    ready: list[AgentEvent] | None  # events that need no turn: a replay or no model
    turn: AsyncGenerator[AgentEvent] | None = None


async def _admit(
    request: Request,
    response: Response,
    body: ChatRequest,
    owner: Annotated[UUID, Depends(require_user)],
) -> AsyncIterator[_Admitted]:
    """Refuse or admit before the response starts, and close the turn after it ends.

    A client that disconnects can leave the turn paused between two events, where
    cancellation does not reach it. Closing it here stores the reply as interrupted.
    """
    state = request.app.state
    settings: Settings = state.settings
    if len(body.message) > settings.chat_max_message_chars:
        error = {"type": "value_error", "loc": ("body", "message"), "msg": "message is too long"}
        raise RequestValidationError([error])
    cid = body.conversation_id
    if cid is not None:
        async with state.engine.connect() as conn:
            if await conversations.get_owned(conn, owner, cid) is None:
                raise HTTPException(
                    404, "Conversation not found", headers={"Cache-Control": "no-store"}
                )
    # A repeated turn_key is answered from storage: no limit applies because nothing runs.
    ready: list[AgentEvent] | None = await replay_turn(state.engine, owner, cid, body.turn_key)
    if ready is None:
        if cid is not None:
            async with state.engine.connect() as conn:
                sent = await conversations.count_user_messages(conn, owner, cid)
            if sent >= settings.chat_max_user_messages:
                raise ApiError(409, "conversation_full", FULL)
        if getattr(state, "gateway", None) is None:
            ready = [Error("llm_unavailable", UNAVAILABLE)]
        else:
            await check_chat_limit(request, owner)
    response.headers["Cache-Control"] = "no-store"
    admitted = _Admitted(owner, body, ready)
    try:
        yield admitted
    finally:
        if admitted.turn is not None:
            await admitted.turn.aclose()


# Spelled out: with a model, FastAPI would document errors as text/event-stream too.
_ERROR: dict[str, Any] = {
    "description": "Refused before the stream started",
    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ErrorResponse"}}},
}


@router.post(
    "/chat",
    response_class=EventSourceResponse,
    responses={
        200: {
            "description": "Events: token (TokenPayload), tool_status (ToolStatusPayload), "
            "jobs (JobsPayload), then exactly one of done (DonePayload) or error (ErrorPayload)."
        },
        401: _ERROR,
        404: _ERROR,
        409: _ERROR,
        422: _ERROR,
        429: _ERROR,
    },
)
async def chat(
    request: Request, admitted: Annotated[_Admitted, Depends(_admit)]
) -> AsyncIterator[ServerSentEvent]:
    if admitted.ready is not None:
        for event in admitted.ready:
            yield _sse(event)
        return
    state = request.app.state
    ended = False
    try:
        admitted.turn = run_turn(
            engine=state.engine,
            gateway=state.gateway,
            settings=state.settings,
            owner=admitted.owner,
            conversation_id=admitted.body.conversation_id,
            message=admitted.body.message,
            turn_key=admitted.body.turn_key,
            embedder=getattr(state, "embedder", None),
        )
        async for event in admitted.turn:
            ended = isinstance(event, Done | Error)
            yield _sse(event)
    except Exception as exc:
        log.error("chat_stream_failed", error_type=type(exc).__name__)
        if not ended:
            yield _sse(Error("internal", _FAILED))
