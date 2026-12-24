"""Search, job page, impression and chat limits on a Postgres fixed-window counter (SEC-04).

Search has two hourly buckets per new search: the account, or a signed ``rk_gid`` cookie for
guests, and an HMAC of the client IP (never the raw IP). Cursor (load-more) requests are not
counted, and a refused search is. Job pages have one hourly bucket per IP, apart from the
search ones.
Batches of seen jobs have one hourly bucket per user, which holds no address.

Chat has two daily (UTC) buckets per new turn: the account and an HMAC of the client IP. They
are counted together or not at all, so a refused message uses no allowance.

Log-ins and sign-ups are counted per address and per email, both as an HMAC.
"""

import hashlib
import hmac
import ipaddress
import math
import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import Request, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ranker.api.errors import RateLimited
from ranker.services import sessions
from ranker.settings import Settings

COOKIE = "rk_gid"
COOKIE_MAX_AGE = 30 * 24 * 3600
WINDOW = timedelta(hours=1)

_HIT_SQL = text(
    "INSERT INTO rate_limit_counters (bucket, window_start, count) "
    "VALUES (:bucket, date_bin(CAST(:window AS interval), :now, TIMESTAMPTZ '2000-01-01'), 1) "
    "ON CONFLICT (bucket, window_start) DO UPDATE SET count = rate_limit_counters.count + 1 "
    "RETURNING count, window_start"
)


async def _hit_on(
    conn: AsyncConnection, bucket: str, now: datetime, window: str
) -> tuple[int, datetime]:
    row = (await conn.execute(_HIT_SQL, {"bucket": bucket, "window": window, "now": now})).one()
    return int(row[0]), row[1]


async def _hit(
    engine: AsyncEngine, bucket: str, now: datetime, window: str = "1 hour"
) -> tuple[int, datetime]:
    async with engine.begin() as conn:
        return await _hit_on(conn, bucket, now, window)


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret.get_secret_value(), salt="rk-gid-v1")


def _guest_id(request: Request, settings: Settings) -> UUID:
    if raw := request.cookies.get(COOKIE):
        try:
            return UUID(hex=str(_serializer(settings).loads(raw, max_age=COOKIE_MAX_AGE)["gid"]))
        except BadSignature, KeyError, TypeError, ValueError:
            pass
    return uuid.uuid4()


def client_ip(request: Request, settings: Settings) -> str:
    """Real client IP. Trust boundary: X-Forwarded-For is honoured only when
    RATE_LIMIT_TRUST_XFF is set (prod, where Caddy is the only published port and
    overwrites the header for untrusted clients). Only the last hop, the one Caddy added,
    is used; earlier entries are client-controlled."""
    if settings.rate_limit_trust_xff:
        last = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        if last:
            return last
    return request.client.host if request.client else "unknown"


def normalize_ip(ip: str) -> str:
    """IPv4 stays whole; IPv6 is cut to its /64; IPv4-mapped IPv6 counts as the IPv4."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False).network_address)
    return str(addr)


def _private(settings: Settings, value: str) -> str:
    key = settings.session_secret.get_secret_value().encode()
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()[:32]


def _ip_bucket(settings: Settings, ip: str, prefix: str = "search:ip:") -> str:
    return prefix + _private(settings, normalize_ip(ip))


async def rate_limit_search(request: Request, response: Response) -> UUID | None:
    settings: Settings = request.app.state.settings
    if not settings.rate_limit_enabled or request.query_params.get("cursor"):
        request.state.guest_id = None
        return None
    gid = _guest_id(request, settings)
    request.state.guest_id = gid
    response.set_cookie(
        COOKIE,
        _serializer(settings).dumps({"gid": gid.hex}),
        max_age=COOKIE_MAX_AGE,
        path="/api",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    engine: AsyncEngine = request.app.state.engine
    now = datetime.now(UTC)
    ip = client_ip(request, settings)
    session = await sessions.current(request)
    checks = (
        (f"search:u:{session.user_id}", settings.rate_limit_user_per_hour)
        if session and not session.is_guest
        else (f"search:g:{gid}", settings.rate_limit_guest_per_hour),
        (_ip_bucket(settings, ip), settings.rate_limit_ip_per_hour),
    )
    worst: int | None = None
    for bucket, limit in checks:
        count, start = await _hit(engine, bucket, now)
        if count > limit:
            wait = max(1, math.ceil((start + WINDOW - now).total_seconds()))
            worst = max(worst or 0, wait)
    if worst is not None:
        raise RateLimited(retry_after=worst)
    return gid


async def rate_limit_job(request: Request) -> None:
    """Scoring a job page can run an embedding, so one address cannot ask for it endlessly."""
    settings: Settings = request.app.state.settings
    if not settings.rate_limit_enabled:
        return
    now = datetime.now(UTC)
    bucket = _ip_bucket(settings, client_ip(request, settings), prefix="job:ip:")
    count, start = await _hit(request.app.state.engine, bucket, now)
    if count > settings.rate_limit_job_ip_per_hour:
        wait = max(1, math.ceil((start + WINDOW - now).total_seconds()))
        raise RateLimited(retry_after=wait)


async def rate_limit_impressions(request: Request, owner: UUID) -> None:
    """Browsers send views on their own, so they never count against searching or chat."""
    settings: Settings = request.app.state.settings
    if not settings.rate_limit_enabled:
        return
    now = datetime.now(UTC)
    count, start = await _hit(request.app.state.engine, f"imp:u:{owner}", now)
    if count > settings.rate_limit_impressions_per_hour:
        wait = max(1, math.ceil((start + WINDOW - now).total_seconds()))
        raise RateLimited(retry_after=wait)


async def check_chat_limit(request: Request, owner: UUID) -> None:
    """Count one chat turn, or raise ``RateLimited`` and count nothing.

    The upsert locks each counter row until commit, so concurrent turns queue behind one
    another. Buckets are always taken account first, then address, which rules out deadlock.
    """
    settings: Settings = request.app.state.settings
    if not settings.rate_limit_enabled:
        return
    engine: AsyncEngine = request.app.state.engine
    now = datetime.now(UTC)
    ip_bucket = _ip_bucket(settings, client_ip(request, settings), prefix="chat:ip:")
    async with engine.begin() as conn:
        is_guest = await conn.scalar(text("SELECT is_guest FROM users WHERE id=:id"), {"id": owner})
        account = (
            (f"chat:u:{owner}", settings.rate_limit_chat_user_per_day)
            if is_guest is False
            else (f"chat:g:{owner}", settings.rate_limit_chat_guest_per_day)
        )
        worst: int | None = None
        for bucket, limit in (account, (ip_bucket, settings.rate_limit_chat_ip_per_day)):
            count, start = await _hit_on(conn, bucket, now, "1 day")
            if count > limit:
                wait = max(1, math.ceil((start + timedelta(days=1) - now).total_seconds()))
                worst = max(worst or 0, wait)
        if worst is not None:
            raise RateLimited(retry_after=worst)  # leaving the block rolls the hits back


async def _check(
    request: Request, checks: list[tuple[str, int]], window: str, length: timedelta
) -> None:
    """Count in order and stop at the first full bucket, so later ones do not see it."""
    engine: AsyncEngine = request.app.state.engine
    now = datetime.now(UTC)
    for bucket, limit in checks:
        count, start = await _hit(engine, bucket, now, window)
        if count > limit:
            wait = max(1, math.ceil((start + length - now).total_seconds()))
            raise RateLimited(retry_after=wait)


async def check_login_limit(request: Request, email: str) -> None:
    """Counted before the password is checked, so guessing cannot use up the server either.

    The email bucket is shared by every address, so it comes last: attempts refused for their
    own address must not lock the owner out from another one.
    """
    settings: Settings = request.app.state.settings
    if not settings.rate_limit_enabled:
        return
    ip = normalize_ip(client_ip(request, settings))
    checks = [
        (
            f"login:both:{_private(settings, f'{ip}|{email}')}",
            settings.rate_limit_login_per_window,
        ),
        (f"login:ip:{_private(settings, ip)}", settings.rate_limit_login_ip_per_window),
        (f"login:email:{_private(settings, email)}", settings.rate_limit_login_email_per_window),
    ]
    await _check(request, checks, "15 minutes", timedelta(minutes=15))


async def check_register_limit(request: Request) -> None:
    settings: Settings = request.app.state.settings
    if not settings.rate_limit_enabled:
        return
    bucket = _ip_bucket(settings, client_ip(request, settings), prefix="register:ip:")
    await _check(request, [(bucket, settings.rate_limit_register_ip_per_hour)], "1 hour", WINDOW)
