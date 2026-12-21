"""Merge observed skip signals without mutating approved preferences."""

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from ranker.services.profile_models import Preferences

type SkipReason = Literal[
    "too_senior", "wrong_location", "wrong_stack", "job_closed", "not_interested"
]


@dataclass(frozen=True)
class FeedbackState:
    saved_ids: frozenset[int]
    skipped_ids: frozenset[int]
    avoided_cities: frozenset[str]
    avoided_skills: frozenset[str]
    avoided_seniority: frozenset[str]
    preference_hash: str


def merge_preferences(
    explicit: Preferences,
    skills: list[str],
    saved: set[int],
    skipped: dict[int, tuple[SkipReason, list[str]]],
) -> FeedbackState:
    """Apply explicit choices on every read, including edits made after a skip."""

    def inferred(reason: SkipReason, allowed: list[str]) -> frozenset[str]:
        wanted = {s.casefold() for s in allowed}
        return frozenset(
            v
            for why, values in skipped.values()
            if why == reason
            for v in values
            if v and v.casefold() not in wanted
        )

    cities = inferred("wrong_location", explicit.cities)
    stack = inferred("wrong_stack", skills + explicit.must_have_skills)
    levels = inferred("too_senior", list(explicit.seniority))
    payload = json.dumps(
        [explicit.model_dump(), sorted(cities), sorted(stack), sorted(levels)], sort_keys=True
    )
    return FeedbackState(
        frozenset(saved),
        frozenset(skipped),
        cities,
        stack,
        levels,
        hashlib.sha256(payload.encode()).hexdigest(),
    )
