"""Opaque, independently revocable guest sessions."""

import secrets
from dataclasses import dataclass
from uuid import UUID

from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.settings import Settings

COOKIE = "rk_session"
MAX_AGE = 30 * 86400


@dataclass(frozen=True)
class Session:
    id: UUID
    user_id: UUID
    csrf_token: str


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
            SELECT s.id, s.user_id, s.csrf_token
            FROM sessions s JOIN users u ON u.id=s.user_id
            WHERE s.id=:sid AND s.expires_at > now() AND u.is_guest
        """),
                {"sid": sid},
            )
        ).first()
    return Session(*row) if row else None


async def create(engine: AsyncEngine) -> Session:
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text("""
            WITH guest AS (INSERT INTO users DEFAULT VALUES RETURNING id)
            INSERT INTO sessions (user_id,csrf_token,expires_at)
            SELECT id,:csrf,now()+make_interval(secs => :age) FROM guest
            RETURNING id,user_id,csrf_token
        """),
                {"age": MAX_AGE, "csrf": secrets.token_urlsafe(32)},
            )
        ).one()
    return Session(*row)
