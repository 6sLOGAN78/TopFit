"""Rocchio feedback vector: what a user's saves and skips have in common (RANK-09).

It only feeds the ``feedback`` ranking feature, never retrieval. The profile vector is left
out because ``sem`` already scores it.
"""

import json
import math
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.embeddings.service import vector_literal

type Example = tuple[Sequence[float], datetime]

NEWEST = 50
_SECONDS_PER_DAY = 86_400
_MIN_NORM = 1e-6


def _weighted_mean(
    examples: Sequence[Example], now: datetime, decay: float, limit: int
) -> list[float]:
    newest = sorted(examples, key=lambda e: e[1], reverse=True)[:limit]
    weights = [decay ** ((now - at).total_seconds() / _SECONDS_PER_DAY) for _, at in newest]
    total = math.fsum(weights)
    columns = zip(*(vector for vector, _ in newest), strict=True)
    return [math.sumprod(weights, column) / total for column in columns]


def rocchio(
    saved: Sequence[Example],
    skipped: Sequence[Example],
    now: datetime,
    beta: float = 0.6,
    gamma: float = 0.3,
    decay: float = 0.97,
    limit: int = NEWEST,
) -> list[float] | None:
    """``beta * mean(saved) - gamma * mean(skipped)`` at unit length, or None without a signal.

    Each mean is weighted by ``decay ** age_in_days``. Ageing scales every weight alike, so the
    result does not depend on ``now`` and needs no refresh as time passes.
    """
    parts = [
        [factor * x for x in _weighted_mean(examples, now, decay, limit)]
        for factor, examples in ((beta, saved), (-gamma, skipped))
        if examples
    ]
    if not parts:
        return None
    total = [math.fsum(values) for values in zip(*parts, strict=True)]
    norm = math.hypot(*total)
    return [x / norm for x in total] if norm > _MIN_NORM else None


# job_state holds only what is true now, so an undone save or skip leaves no trace. The four
# attribute reasons are absent: they act through avoid sets or say nothing about taste.
_EXAMPLES = text("""
    SELECT j.embedding::text AS vec,i.created_at
    FROM job_state s JOIN interactions i ON i.id=s.id JOIN jobs j ON j.id=s.job_id
    WHERE s.user_id=:owner AND s.action=:action
      AND (s.action='save' OR s.reason='not_interested')
      AND j.embedding IS NOT NULL AND j.embedding_model=:model
    ORDER BY s.id DESC LIMIT :limit
""")


async def recompute_feedback(engine: AsyncEngine, owner: UUID, model: str, version: int) -> bool:
    """Store the vector unless it already covers ``version``. Returns whether it was computed.

    The row lock makes ``record`` wait, so the stored version and the state read here agree.
    A deleted user has no row to lock, so a late task writes nothing.
    """
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text("""SELECT feedback_version,feedback_vector_version FROM user_profiles
                WHERE user_id=:owner FOR UPDATE"""),
                {"owner": owner},
            )
        ).first()
        if row is None or row.feedback_vector_version >= version:
            return False
        examples: dict[str, list[Example]] = {}
        for action in ("save", "skip"):
            rows = await conn.execute(
                _EXAMPLES, {"owner": owner, "action": action, "model": model, "limit": NEWEST}
            )
            examples[action] = [(json.loads(r.vec), r.created_at) for r in rows]
        vector = rocchio(examples["save"], examples["skip"], datetime.now(UTC))
        await conn.execute(
            text("""
            UPDATE user_profiles SET feedback_vector=CAST(:vector AS vector),
                feedback_vector_version=:version,feedback_vector_model=:model
            WHERE user_id=:owner
        """),
            {
                "owner": owner,
                "vector": None if vector is None else vector_literal(vector),
                "version": row.feedback_version,
                "model": model,
            },
        )
        return True
