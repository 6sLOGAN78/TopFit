"""Serialized state transitions and ownership checks shared by HTTP and future tools."""

from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ranker.services import memory
from ranker.services.preferences import FeedbackState, SkipReason, merge_preferences
from ranker.services.profile_models import Preferences
from ranker.tasks.queue import enqueue_on

MAX_ID = 2**63 - 1
# Saves and skips come in bursts; one recompute then covers all of them.
FEEDBACK_DELAY_SECONDS = 30
_UNDOES = {"unsave": "save", "unskip": "skip"}


class Interaction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: int = Field(gt=0, le=MAX_ID, strict=True)
    action: Literal[
        "save",
        "skip",
        "unsave",
        "unskip",
        "click",
        "apply_click",
        "thumbs_up",
        "thumbs_down",
    ]
    reason: SkipReason | None = None
    search_log_id: UUID | None = None
    position: int | None = Field(default=None, gt=0, le=32767, strict=True)

    @model_validator(mode="after")
    def check_reason(self) -> Self:
        if (self.action == "skip") != (self.reason is not None):
            raise ValueError("Only skips require a reason")
        return self


class MissingTarget(Exception):
    """The target is missing or belongs to another guest."""


async def load_feedback(conn: AsyncConnection, owner: UUID) -> FeedbackState:
    rows = await conn.execute(
        text("""
        SELECT s.job_id,s.action,s.reason,s.observed,p.preferences,p.profile->'skills' AS skills
        FROM user_profiles p LEFT JOIN job_state s USING(user_id) WHERE p.user_id=:owner
    """),
        {"owner": owner},
    )
    saved: set[int] = set()
    skipped: dict[int, tuple[SkipReason, list[str]]] = {}
    explicit = Preferences()
    skills: list[str] = []
    for idx, row in enumerate(rows):
        if idx == 0:
            explicit = Preferences.model_validate(row.preferences)
            skills = row.skills or []
        if row.action == "save":
            saved.add(row.job_id)
        elif row.action == "skip":
            skipped[row.job_id] = (row.reason, row.observed)
    explicit = await memory.effective_preferences(conn, owner, explicit)
    return merge_preferences(explicit, skills, saved, skipped)


async def record(engine: AsyncEngine, owner: UUID, event: Interaction) -> None:
    params = {"owner": owner, **event.model_dump()}
    opened = event.action in {"click", "apply_click"}
    async with engine.begin() as conn:
        if not await conn.scalar(text("SELECT id FROM users WHERE id=:owner FOR UPDATE"), params):
            raise MissingTarget
        job = (
            await conn.execute(
                text("""
            SELECT seniority,cities,city,skills FROM jobs WHERE id=:job_id
        """),
                params,
            )
        ).one_or_none()
        if job is None:
            raise MissingTarget
        if event.search_log_id is not None:
            # The stored order decides. A position sent by the client may only agree with it.
            position = await conn.scalar(
                text("""
                SELECT array_position(ranked_ids,CAST(:job_id AS bigint)) FROM search_logs
                WHERE id=:search_log_id AND user_id=:owner FOR KEY SHARE
            """),
                params,
            )
            if position is None or event.position not in {None, position}:
                raise MissingTarget
            params["position"] = position
        if opened and await conn.scalar(
            text("""
            SELECT 1 FROM interactions WHERE user_id=:owner AND action=:action AND job_id=:job_id
              AND search_log_id IS NOT DISTINCT FROM CAST(:search_log_id AS uuid) LIMIT 1
        """),
            params,
        ):
            return  # Counted already; the lock on the user keeps two requests from racing.
        undoes = _UNDOES.get(event.action)
        stateful = undoes is not None or event.action in {"save", "skip"}
        if stateful:
            current = (
                await conn.execute(
                    text("""
                SELECT action,reason FROM job_state WHERE user_id=:owner AND job_id=:job_id
            """),
                    params,
                )
            ).first()
            if current == (event.action, event.reason):
                return
            if undoes and (not current or current.action != undoes):
                return
        event_id = await conn.scalar(
            text("""
            INSERT INTO interactions(user_id,job_id,action,reason,search_log_id,position)
            VALUES (:owner,:job_id,:action,:reason,:search_log_id,:position) RETURNING id
        """),
            params,
        )
        if not stateful:
            return
        if undoes:
            await conn.execute(
                text("""
                DELETE FROM job_state WHERE user_id=:owner AND job_id=:job_id
            """),
                params,
            )
        else:
            observed: list[str] = []
            if event.reason == "too_senior" and job.seniority != "unknown":
                observed = [job.seniority]
            elif event.reason == "wrong_location":
                observed = job.cities or ([job.city] if job.city else [])
            elif event.reason == "wrong_stack":
                observed = job.skills
            await conn.execute(
                text("""
                INSERT INTO job_state(user_id,job_id,id,action,reason,observed)
                VALUES (:owner,:job_id,:id,:action,:reason,CAST(:observed AS text[]))
                ON CONFLICT(user_id,job_id) DO UPDATE SET id=excluded.id,
                    action=excluded.action,reason=excluded.reason,observed=excluded.observed
            """),
                {**params, "id": event_id, "observed": observed},
            )
        version = await conn.scalar(
            text("""
            INSERT INTO user_profiles(user_id,feedback_version) VALUES (:owner,1)
            ON CONFLICT(user_id) DO UPDATE SET feedback_version=user_profiles.feedback_version+1
            RETURNING feedback_version
        """),
            params,
        )
        # One key per version: a key per user would be ignored while its task is running, and
        # this change would be lost. Tasks whose version is already covered exit early.
        await enqueue_on(
            conn,
            "feedback_recompute",
            {"user_id": str(owner), "version": version},
            dedupe_key=f"feedback:{owner}:{version}",
            delay_seconds=FEEDBACK_DELAY_SECONDS,
            user_id=owner,
        )
