"""Email and password accounts (SEC-02).

Registering turns the guest's own row into an account, so nothing has to move. Logging in from
a guest session moves the guest's rows into the account and deletes the guest, all in one
transaction. There is no email service, so addresses are not verified and a lost password
cannot be reset.
"""

import re
from uuid import UUID

import anyio
import anyio.to_thread
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ranker.llm.client import BUDGET_LOCK_KEY
from ranker.services import memory, sessions
from ranker.services.profile_models import Preferences
from ranker.tasks.queue import enqueue_on

MIN_PASSWORD, MAX_PASSWORD = 10, 128
MAX_EMAIL = 254
_EMAIL = re.compile(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+")
_HASHER = PasswordHasher()
# Checked when the email is unknown, so that answer takes as long as a wrong password.
_NO_ACCOUNT = _HASHER.hash("no account has this password")

# Rows that change owner as they are. ``MERGED_TABLES`` lists the ones that need more care;
# a test checks that together they cover every table with a user_id column.
_MOVE_ACTIVITY = (
    text("UPDATE interactions SET user_id=:account WHERE user_id=:guest"),
    text("UPDATE job_impressions SET user_id=:account WHERE user_id=:guest"),
    text("UPDATE search_logs SET user_id=:account WHERE user_id=:guest"),
)
_MOVE = (
    text("UPDATE llm_calls SET user_id=:account WHERE user_id=:guest"),
    text("UPDATE conversations SET user_id=:account WHERE user_id=:guest"),
    text("UPDATE user_memories SET user_id=:account WHERE user_id=:guest"),
    text("UPDATE memory_effects SET user_id=:account WHERE user_id=:guest"),
)
MOVED_TABLES = frozenset(str(statement).split()[1] for statement in _MOVE_ACTIVITY + _MOVE)
MERGED_TABLES = frozenset(
    {"sessions", "user_profiles", "job_state", "tasks", "messages", "memory_source_guards"}
    | {"rerank_cache"}  # scores for the guest's profile; dropped
)


class EmailTaken(Exception):
    pass


class NotGuest(Exception):
    """The session already belongs to an account, or its user is gone."""


def normalize_email(raw: str) -> str:
    """Raises ``ValueError`` without repeating the address."""
    email = raw.strip().lower()
    if len(email) > MAX_EMAIL or not email.isprintable() or not _EMAIL.fullmatch(email):
        raise ValueError("Enter a valid email address")
    return email


def _matches(hashed: str, password: str) -> bool:
    try:
        return _HASHER.verify(hashed, password)
    except VerificationError, InvalidHashError:
        return False


async def register(
    engine: AsyncEngine,
    limiter: anyio.CapacityLimiter,
    session: sessions.Session,
    email: str,
    password: str,
) -> sessions.Session:
    """Turn the session's guest into an account and replace all of its sessions."""
    hashed = await anyio.to_thread.run_sync(_HASHER.hash, password, limiter=limiter)
    try:
        async with engine.begin() as conn:
            upgraded = await conn.scalar(
                text("""
                UPDATE users SET is_guest=false,email=:email,password_hash=:hash
                WHERE id=:id AND is_guest RETURNING id
            """),
                {"id": session.user_id, "email": email, "hash": hashed},
            )
            if upgraded is None:
                raise NotGuest
            await conn.execute(
                text("DELETE FROM sessions WHERE user_id=:id"), {"id": session.user_id}
            )
            return await sessions.start(conn, session.user_id)
    except IntegrityError:
        raise EmailTaken from None


async def login(
    engine: AsyncEngine,
    limiter: anyio.CapacityLimiter,
    session: sessions.Session,
    email: str,
    password: str,
) -> sessions.Session | None:
    """A new session for the account, or None for a wrong email or password alike."""
    async with engine.connect() as conn:
        account = (
            await conn.execute(
                text("SELECT id,password_hash FROM users WHERE email=:email"), {"email": email}
            )
        ).first()
    stored: str = account.password_hash if account else _NO_ACCOUNT
    correct = await anyio.to_thread.run_sync(_matches, stored, password, limiter=limiter)
    if account is None or not correct:
        return None
    renewed = None
    if _HASHER.check_needs_rehash(stored):
        renewed = await anyio.to_thread.run_sync(_HASHER.hash, password, limiter=limiter)
    async with engine.begin() as conn:
        # Same order as erasure: the budget lock first, then the user rows.
        await conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": BUDGET_LOCK_KEY})
        if not await conn.scalar(
            text("SELECT id FROM users WHERE id=:id AND NOT is_guest FOR UPDATE"),
            {"id": account.id},
        ):
            return None  # deleted while the password was being checked
        if renewed:
            await conn.execute(
                text("UPDATE users SET password_hash=:hash WHERE id=:id"),
                {"id": account.id, "hash": renewed},
            )
        if await conn.scalar(
            text("SELECT id FROM users WHERE id=:id AND is_guest FOR UPDATE"),
            {"id": session.user_id},
        ):
            await _merge(conn, session.user_id, account.id)
        await conn.execute(text("DELETE FROM sessions WHERE id=:id"), {"id": session.id})
        return await sessions.start(conn, account.id)


async def _merge(conn: AsyncConnection, guest: UUID, account: UUID) -> None:
    """Give the guest's rows to the account and delete the guest. Both users are locked.

    The account keeps its own role. What a tester searched, saw, opened and saved is not moved:
    it goes with the guest, or it would count as real use of the account.
    """
    ids = {"guest": guest, "account": account}
    tester = await conn.scalar(text("SELECT role='tester' FROM users WHERE id=:guest"), ids)
    # A reply still being written belongs to the guest and can no longer be stored, so its
    # lease would only keep the conversation closed.
    await conn.execute(
        text("""
        UPDATE messages SET user_id=:account,
            tool_calls=CASE WHEN role='tool' AND tool_calls->0->>'type'='lease'
                THEN NULL ELSE tool_calls END
        WHERE user_id=:guest
    """),
        ids,
    )
    for statement in _MOVE if tester else _MOVE_ACTIVITY + _MOVE:
        await conn.execute(statement, ids)
    if not tester:
        # Interaction ids grow with time, so the higher one is the later decision about a job.
        await conn.execute(
            text("""
            INSERT INTO job_state(user_id,job_id,id,action,reason,observed)
            SELECT :account,job_id,id,action,reason,observed FROM job_state WHERE user_id=:guest
            ON CONFLICT(user_id,job_id) DO UPDATE SET id=excluded.id,action=excluded.action,
                reason=excluded.reason,observed=excluded.observed
            WHERE excluded.id>job_state.id
        """),
            ids,
        )
    await conn.execute(
        text("""
        INSERT INTO memory_source_guards(user_id,source_key,created_at)
        SELECT :account,source_key,created_at FROM memory_source_guards WHERE user_id=:guest
        ON CONFLICT DO NOTHING
    """),
        ids,
    )
    await _merge_profile(conn, guest, account)
    # The payload names the owner too. Feedback is recomputed below for the merged saves.
    await conn.execute(
        text("DELETE FROM tasks WHERE user_id=:guest AND kind='feedback_recompute'"), ids
    )
    await conn.execute(
        text("""
        UPDATE tasks SET user_id=:account,payload=CAST(replace(payload::text,
            CAST(CAST(:guest AS uuid) AS text),CAST(CAST(:account AS uuid) AS text)) AS jsonb)
        WHERE user_id=:guest
    """),
        ids,
    )
    version = await conn.scalar(
        text("""
        UPDATE user_profiles SET feedback_version=feedback_version+1
        WHERE user_id=:account RETURNING feedback_version
    """),
        ids,
    )
    await enqueue_on(
        conn,
        "feedback_recompute",
        {"user_id": str(account), "version": version},
        dedupe_key=f"feedback:{account}:{version}",
        user_id=account,
    )
    await conn.execute(
        text("DELETE FROM rate_limit_counters WHERE bucket=ANY(CAST(:buckets AS text[]))"),
        {"buckets": [f"chat:g:{guest}", f"imp:u:{guest}"]},
    )
    await conn.execute(text("DELETE FROM users WHERE id=:guest"), ids)


async def _merge_profile(conn: AsyncConnection, guest: UUID, account: UUID) -> None:
    """The account's profile and preferences win; the guest's fill what it does not have."""
    ids = {"guest": guest, "account": account}
    await memory.lock_profile(conn, account)
    await conn.execute(
        text("""
        UPDATE user_profiles a SET profile=g.profile,skills_unmapped=g.skills_unmapped,
            embedding=g.embedding,embedding_model=g.embedding_model
        FROM user_profiles g
        WHERE a.user_id=:account AND g.user_id=:guest AND a.profile='{}' AND g.profile<>'{}'
    """),
        ids,
    )
    await conn.execute(
        text("""
        UPDATE user_profiles a SET resume_text=g.resume_text FROM user_profiles g
        WHERE a.user_id=:account AND g.user_id=:guest AND a.resume_text IS NULL
    """),
        ids,
    )
    stored = await conn.scalar(
        text("SELECT preferences FROM user_profiles WHERE user_id=:account"), ids
    )
    if Preferences.model_validate(stored) == Preferences():
        await conn.execute(
            text("""
            UPDATE user_profiles a SET preferences=g.preferences FROM user_profiles g
            WHERE a.user_id=:account AND g.user_id=:guest
        """),
            ids,
        )
    await memory.refresh_hash(conn, account)


class UnknownUser(Exception):
    pass


class NeedsPassword(Exception):
    """A guest's cookie is no proof of who they are, so a guest cannot be an admin."""


async def set_role(
    engine: AsyncEngine, role: str, *, email: str | None, user_id: UUID | None
) -> UUID:
    """Give one existing user a role. Only the command line calls this (D-09)."""
    async with engine.begin() as conn:
        user = (
            await conn.execute(
                text("""
                SELECT id,is_guest FROM users
                WHERE id=CAST(:id AS uuid) OR email=CAST(:email AS text) FOR UPDATE
            """),
                {"id": user_id, "email": email},
            )
        ).first()
        if user is None:
            raise UnknownUser
        if role == "admin" and user.is_guest:
            raise NeedsPassword
        await conn.execute(
            text("UPDATE users SET role=:role WHERE id=:id"), {"role": role, "id": user.id}
        )
        found: UUID = user.id
        return found
