"""Agent tool schemas (SPEC 11.2 subset), the cacheable static prefix and its size estimate.

No tool takes a user or owner argument: identity always comes from the server-side session.
Bounds are not encoded in the JSON schemas (structured-output limits); ``validate_bounds``
applies them locally and raises ``LLMOutputInvalid`` so a bad tool call is rejected before it
executes.
"""

import json
import math
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict

from ranker.llm.errors import LLMOutputInvalid
from ranker.llm.schemas import ProfileSeniority, StructuredPref

SYSTEM_PROMPT_PATH = Path(__file__).parent / "prompts" / "system.md"

# Minimum cacheable prompt length per model, from the Anthropic prompt-caching docs
# (https://platform.claude.com/docs/en/build-with-claude/prompt-caching, "Cache limitations",
# fetched 2026-12-22): 512 tokens for Claude Sonnet 5.5 and Haiku 5.5. Unknown models assume
# the highest documented minimum (4096) and are not expected to cache.
CACHE_MIN_PREFIX_TOKENS: dict[str, int] = {
    "claude-sonnet-5-5": 512,
    "claude-haiku-5-5": 512,
}
CACHE_MIN_DEFAULT_TOKENS = 4096
# Sized at 1.5 x 1024 regardless of model: the character-based estimate below can undercount
# real tokens, so the prefix keeps a wide margin over every documented minimum we rely on.
CACHE_PREFIX_TARGET_TOKENS = 1536

MAX_INT32 = 2147483647
SEARCH_LIMIT_DEFAULT = 10
SEARCH_LIMIT_MAX = 20
COMPARE_MIN, COMPARE_MAX = 2, 3
MAX_PROFILE_VALUES = 40
MAX_PROFILE_CHARS = 100


def cache_min_tokens(model: str) -> int:
    return CACHE_MIN_PREFIX_TOKENS.get(model, CACHE_MIN_DEFAULT_TOKENS)


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _positive_job_id(job_id: int) -> None:
    if not 0 < job_id <= MAX_INT32:
        raise LLMOutputInvalid("job_id out of range")


class SearchToolFilters(_Args):
    """Hard-filter subset of Preferences plus ``posted_within_days``. All fields nullable."""

    cities: list[str] | None
    remote_types: list[Literal["onsite", "hybrid", "remote"]] | None
    employment_types: list[Literal["full_time", "internship", "contract", "part_time"]] | None
    seniority: list[ProfileSeniority] | None
    min_salary_inr_annual: int | None
    posted_within_days: int | None


class SearchJobsArgs(_Args):
    query: str
    filters: SearchToolFilters | None = None
    limit: int | None = None

    def validate_bounds(self) -> Self:
        limit = SEARCH_LIMIT_DEFAULT if self.limit is None else self.limit
        if not 1 <= limit <= SEARCH_LIMIT_MAX:
            raise LLMOutputInvalid("limit must be between 1 and 20")
        if not self.query.strip():
            raise LLMOutputInvalid("query must not be empty")
        f = self.filters
        if f is not None:
            if f.min_salary_inr_annual is not None and not (
                0 <= f.min_salary_inr_annual <= MAX_INT32
            ):
                raise LLMOutputInvalid("salary out of range")
            if f.posted_within_days is not None and not 1 <= f.posted_within_days <= 90:
                raise LLMOutputInvalid("posted_within_days must be between 1 and 90")
        return self.model_copy(update={"limit": limit})


class GetJobDetailsArgs(_Args):
    job_id: int

    def validate_bounds(self) -> Self:
        _positive_job_id(self.job_id)
        return self


class UpdatePreferencesArgs(_Args):
    patch: StructuredPref

    def validate_bounds(self) -> Self:
        salary = self.patch.min_salary_inr_annual
        if salary is not None and not 0 <= salary <= MAX_INT32:
            raise LLMOutputInvalid("salary out of range")
        return self


class SaveJobArgs(_Args):
    job_id: int

    def validate_bounds(self) -> Self:
        _positive_job_id(self.job_id)
        return self


class CompareJobsArgs(_Args):
    job_ids: list[int]

    def validate_bounds(self) -> Self:
        ids = list(dict.fromkeys(self.job_ids))
        if not COMPARE_MIN <= len(ids) <= COMPARE_MAX:
            raise LLMOutputInvalid("compare 2 or 3 different jobs")
        for job_id in ids:
            _positive_job_id(job_id)
        return self.model_copy(update={"job_ids": ids})


class GetSavedJobsArgs(_Args):
    pass


class GetRecommendationsArgs(_Args):
    pass


class UpdateProfileArgs(_Args):
    skills: list[str]
    years_experience: float | None
    seniority: ProfileSeniority | None
    primary_roles: list[str]
    location: str | None

    def validate_bounds(self) -> Self:
        if self.years_experience is not None and not 0 <= self.years_experience <= 50:
            raise LLMOutputInvalid("years_experience must be between 0 and 50")
        texts = [*self.skills, *self.primary_roles, self.location or ""]
        if len(texts) > MAX_PROFILE_VALUES or any(len(t) > MAX_PROFILE_CHARS for t in texts):
            raise LLMOutputInvalid("too many or too long profile values")
        return self


TOOL_ARG_MODELS: dict[str, type[_Args]] = {
    "search_jobs": SearchJobsArgs,
    "get_job_details": GetJobDetailsArgs,
    "update_preferences": UpdatePreferencesArgs,
    "save_job": SaveJobArgs,
    "compare_jobs": CompareJobsArgs,
    "get_saved_jobs": GetSavedJobsArgs,
    "get_recommendations": GetRecommendationsArgs,
    "update_profile": UpdateProfileArgs,
}

_DESCRIPTIONS: dict[str, str] = {
    "search_jobs": (
        "Search Ranker's index of currently open jobs and return a ranked short list with a "
        "reason for each match. Use it for any request to find, show or widen jobs. The "
        "query is free text describing the role and skills. Pass hard filters only when the "
        "user stated them. A null filter uses the user's saved preference; 0 for salary or an "
        "empty list switches that saved preference off for this search. Salary is annual INR "
        "(10 LPA = 1000000). limit defaults to 10, max 20."
    ),
    "get_job_details": (
        "Fetch the full record of one job by id, for example to answer a question about its "
        "requirements, salary or location. The id must come from a previous tool result or from "
        "the user's own message."
    ),
    "update_preferences": (
        "Record job preferences the user stated (roles, cities, remote type, salary floor, "
        "seniority, industries, skills, companies to avoid). List fields are additions; the "
        "salary is a set; use empty lists and null for fields that do not change."
    ),
    "save_job": (
        "Save one job to the user's shortlist, only when the user asks to save or bookmark it. "
        "The id must come from a previous tool result."
    ),
    "compare_jobs": (
        "Fetch 2 or 3 jobs side by side when the user asks to compare them. The interface shows "
        "the user a table of their location, salary, level and skills, so the reply only needs "
        "the differences that matter. Ids must come from a previous tool result or from the "
        "user's own message."
    ),
    "get_saved_jobs": (
        "List the jobs on the user's shortlist, newest first, including ones that have closed "
        "since. Use it when the user asks about their saved, bookmarked or shortlisted jobs."
    ),
    "get_recommendations": (
        "Rank the open jobs against the user's stored profile and preferences, without a search "
        "query. Use it when the user asks for recommendations or for jobs that fit them, and "
        "names no role. It needs a profile."
    ),
    "update_profile": (
        "Add facts the user stated about themselves in this chat to their profile: skills they "
        "have, total years of experience, level, roles they have held and where they live. "
        "Skills and roles are added to the stored ones; the other fields are replaced. Use empty "
        "lists and null for what was not stated. What they want in a job is a preference, not a "
        "profile fact."
    ),
}

TOOL_SPECS: tuple[dict[str, Any], ...] = tuple(
    {
        "name": name,
        "description": _DESCRIPTIONS[name],
        "strict": True,
        "input_schema": model.model_json_schema(),
    }
    for name, model in TOOL_ARG_MODELS.items()
)


def load_system_prompt() -> str:
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")


def static_prefix_estimate(tools: Any, system_text: str) -> int:
    """Rough token estimate of the cacheable prefix (tools + static system text): chars / 4."""
    return math.ceil(len(json.dumps(tools, sort_keys=True) + system_text) / 4)
