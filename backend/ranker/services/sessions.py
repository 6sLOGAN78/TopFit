"""Opaque, independently revocable sessions for guests and accounts."""

import secrets
from dataclasses import dataclass
from uuid import UUID

from fastapi import Request
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ranker.settings import Settings

COOKIE = "rk_session"
MAX_AGE = 30 * 86400


@dataclass(frozen=True)
class Session:
    id: UUID
    user_id: UUID
    csrf_token: str
    email: str | None = None

    @property
    def is_guest(self) -> bool:
        return self.email is None  # the users_credentials constraint keeps these in step


def signer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret.get_secret_value(), salt="rk-session-v1")


async def resolve(engine: AsyncEngine, settings: Settings, cookie: str | None) -> Session | None:
    if not cookie:
        return None
    try:
        sid = UUID(str(signer(settings).loads(cookie, max_age=MAX_AGE)))
    except BadData, ValueError:
        return None
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("""
            SELECT s.id, s.user_id, s.csrf_token, u.email
            FROM sessions s JOIN users u ON u.id=s.user_id
            WHERE s.id=:sid AND s.expires_at > now()
        """),
                {"sid": sid},
            )
        ).first()
    return Session(*row) if row else None


async def current(request: Request) -> Session | None:
    """The request's session, looked up once per request."""
    if not hasattr(request.state, "session"):
        state = request.app.state
        request.state.session = await resolve(
            state.engine, state.settings, request.cookies.get(COOKIE)
        )
    found: Session | None = request.state.session
    return found


async def start(conn: AsyncConnection, user_id: UUID) -> Session:
    """A new session for an existing user, with its own CSRF token."""
    row = (
        await conn.execute(
            text("""
        WITH s AS (
            INSERT INTO sessions(user_id,csrf_token,expires_at)
            VALUES (:user,:csrf,now()+make_interval(secs => :age))
            RETURNING id,user_id,csrf_token
        ) SELECT s.id,s.user_id,s.csrf_token,u.email FROM s JOIN users u ON u.id=s.user_id
    """),
            {"user": user_id, "age": MAX_AGE, "csrf": secrets.token_urlsafe(32)},
        )
    ).one()
    return Session(*row)


async def end(engine: AsyncEngine, session_id: UUID) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM sessions WHERE id=:id"), {"id": session_id})


async def create(engine: AsyncEngine) -> Session:
    """A new guest with a session."""
    async with engine.begin() as conn:
        guest = await conn.scalar(text("INSERT INTO users DEFAULT VALUES RETURNING id"))
        return await start(conn, guest)
