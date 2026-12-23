"""Optional guest scoring for already filtered, feature-ranked candidates."""

import asyncio
import hashlib
import json
from dataclasses import dataclass
from itertools import islice
from typing import Literal, Protocol, cast
from uuid import UUID

from ranker.llm.client import LLMGateway
from ranker.llm.errors import BudgetExceeded, LLMOutputInvalid
from ranker.llm.rerank_schema import SYSTEM, ScoreBatch
from ranker.search.config import RerankConfig

PROMPT_VERSION = "score-v1"


class RerankCache(Protocol):
    """Keys and integer scores are indexed by job ID and scoped to one owner."""

    async def get_many(self, owner: UUID, keys: dict[int, str]) -> dict[int, int]: ...

    async def put_many(self, owner: UUID, keys: dict[int, str], scores: dict[int, int]) -> None: ...


@dataclass(frozen=True)
class RerankResult:
    scores: dict[int, int]
    degraded: bool
    reason: Literal["disabled", "budget", "timeout", "invalid", "unavailable"] | None = None


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: object) -> str:
    return hashlib.sha256(_json(value).encode()).hexdigest()


async def rerank(
    *,
    gateway: LLMGateway,
    cache: RerankCache,
    config: RerankConfig,
    owner: UUID,
    profile_hash: str,
    profile: dict[str, object],
    query: str,
    filters: dict[str, object],
    jobs: dict[int, dict[str, object]],
) -> RerankResult:
    """Accept only sanitized profile fields and job facts. Never send the original resume.

    A partial batch would bias ranking toward cached jobs, so failures discard all scores.
    Explanations remain deterministic in search.rank. Jev parsing access does not enable
    Jev scoring.
    """
    if not config.enabled:
        return RerankResult({}, False, "disabled")
    if not jobs:
        return RerankResult({}, False)
    try:
        async with asyncio.timeout(min(config.timeout_s, 2.8)):
            canonical = {
                key: sorted(cast(list[object] | tuple[object, ...], value), key=_json)
                if isinstance(value, (list, tuple))
                else value
                for key, value in filters.items()
            }
            context = {"seeker": profile, "query": " ".join(query.split()), "filters": canonical}
            version = _digest(
                [
                    PROMPT_VERSION,
                    SYSTEM,
                    gateway.model_for_provider(None, "fast"),
                    profile_hash,
                    context,
                ]
            )
            keys = {i: _digest([version, i, jobs[i]]) for i in islice(jobs, config.top_n)}
            hits = await cache.get_many(owner, keys)
            if not hits.keys() <= keys.keys() or any(
                type(score) is not int or not 0 <= score <= 3 for score in hits.values()
            ):
                return RerankResult({}, True, "invalid")
            missing = {i: key for i, key in keys.items() if i not in hits}
            if not missing:
                return RerankResult(hits, False)
            content = _json({**context, "jobs": [{**jobs[i], "job_id": i} for i in missing]})
            batch = await gateway.structured(
                user_id=owner,
                purpose="guest_rerank",
                tier="fast",
                schema=ScoreBatch,
                system=SYSTEM,
                messages=[{"role": "user", "content": content}],
                max_tokens=768,
                est_input_tokens=len(content) + len(SYSTEM) + 2048,
                private=False,  # sanitised profile fields only
            )
            scores = batch.checked(list(missing))
            await cache.put_many(owner, missing, scores)
            return RerankResult(hits | scores, False)
    except BudgetExceeded:
        return RerankResult({}, True, "budget")
    except TimeoutError:
        return RerankResult({}, True, "timeout")
    except ValueError, LLMOutputInvalid:
        return RerankResult({}, True, "invalid")
    except Exception:
        # Keep provider and cache failures out of the search path and logs free of PII.
        return RerankResult({}, True, "unavailable")
