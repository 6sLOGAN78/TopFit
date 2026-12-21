"""Session dependencies and same-origin browser write boundary."""

import hmac
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ranker.api.errors import error_envelope
from ranker.search import ratelimit
from ranker.search.models import ErrorResponse
from ranker.services import erasure, sessions
from ranker.settings import get_settings

router = APIRouter(prefix="/auth", tags=["auth"])


class GuestUser(BaseModel):
    id: UUID
    is_guest: bool = True


class GuestSession(BaseModel):
    user: GuestUser
    csrf_token: str


async def _current(request: Request) -> sessions.Session | None:
    if not hasattr(request.state, "session"):
        state = request.app.state
        request.state.session = await sessions.resolve(
            state.engine, state.settings, request.cookies.get(sessions.COOKIE)
        )
    current: sessions.Session | None = request.state.session
    return current


async def optional_user(request: Request) -> UUID | None:
    current = await _current(request)
    return current.user_id if current else None


async def require_user(request: Request) -> UUID:
    user = await optional_user(request)
    if user is None:
        raise HTTPException(401, "session_required", headers={"Cache-Control": "no-store"})
    return user


def _result(session: sessions.Session, response: Response) -> GuestSession:
    response.headers["Cache-Control"] = "no-store"
    return GuestSession(user=GuestUser(id=session.user_id), csrf_token=session.csrf_token)


@router.post("/guest", responses={403: {"model": ErrorResponse}})
async def bootstrap_guest(request: Request, response: Response) -> GuestSession:
    """Requires the configured Origin and X-Guest-Bootstrap: 1."""
    session = await _current(request)
    if not session:
        state = request.app.state
        settings = state.settings
        session = await sessions.create(state.engine)
        response.set_cookie(
            sessions.COOKIE,
            sessions.signer(settings).dumps(str(session.id)),
            max_age=sessions.MAX_AGE,
            path="/api",
            httponly=True,
            secure=settings.cookie_secure or settings.app_env == "production",
            samesite="lax",
        )
    return _result(session, response)


@router.get("/me", responses={401: {"model": ErrorResponse}})
async def get_me(request: Request, response: Response) -> GuestSession:
    session = await _current(request)
    if session is None:
        raise HTTPException(401, "session_required", headers={"Cache-Control": "no-store"})
    return _result(session, response)


class BrowserBoundary:
    """Reject unsafe requests before body parsing, including multipart writes."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        settings = get_settings()
        self.production = settings.app_env == "production"
        origin = settings.web_origin
        if not origin:
            if self.production and settings.public_hostname:
                origin = f"https://{settings.public_hostname}"
            elif not self.production:
                origin = "http://localhost:3000"
        if origin and (
            not origin.startswith(("http://", "https://")) or "*" in origin or origin == "null"
        ):
            raise ValueError("WEB_ORIGIN must be one explicit HTTP(S) origin")
        self.origin = origin
        self.cors = CORSMiddleware(
            self.guard,
            allow_origins=[origin] if origin else [],
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
            allow_headers=["X-CSRF-Token", "X-Guest-Bootstrap", "Content-Type"],
        )

    async def guard(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope["path"]
        method = scope["method"]
        # Admin ingestion authenticates only via X-Admin-Token, never a cookie.
        if (
            method not in {"GET", "HEAD", "OPTIONS"}
            and path.startswith("/api/")
            and not path.startswith("/api/admin/ingest/")
        ):
            request = Request(scope)
            valid = bool(self.origin and request.headers.getlist("origin") == [self.origin])
            if valid and path == "/api/auth/guest" and method == "POST":
                valid = request.headers.get("x-guest-bootstrap") == "1"
            elif valid:
                session = await _current(request)
                token = request.headers.get("x-csrf-token", "")
                valid = session is not None and hmac.compare_digest(
                    session.csrf_token.encode(), token.encode()
                )
            if not valid:
                await error_envelope(
                    403, "forbidden", "csrf_failed", headers={"Cache-Control": "no-store"}
                )(scope, receive, send)
                return
        await self.app(scope, receive, send)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def secure_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                if self.production:
                    headers["Strict-Transport-Security"] = "max-age=31536000"
            await send(message)

        await self.cors(scope, receive, secure_send)


class DeleteAccount(BaseModel):
    confirm: Literal["DELETE"]


@router.delete(
    "/account",
    status_code=204,
    responses={401: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
async def delete_account(
    body: DeleteAccount,
    request: Request,
    response: Response,
    user: Annotated[UUID, Depends(require_user)],
) -> None:
    state = request.app.state
    headers = {"Cache-Control": "no-store"}
    gid = ratelimit._guest_id(request, state.settings)  # pyright: ignore[reportPrivateUsage]
    try:
        erased = await erasure.erase(state.engine, user, gid)
    except SQLAlchemyError:
        raise HTTPException(503, "Account deletion failed. Try again.", headers=headers) from None
    if not erased:
        raise HTTPException(401, "session_required", headers=headers)
    response.headers.update(headers)
    for name in (sessions.COOKIE, ratelimit.COOKIE):
        response.delete_cookie(
            name,
            path="/api",
            httponly=True,
            samesite="lax",
            secure=state.settings.cookie_secure or state.settings.app_env == "production",
        )
