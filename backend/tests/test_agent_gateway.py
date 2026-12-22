"""Agent tool schemas, cache-eligible prefix and the streaming run_tools primitive."""

from typing import Any

import pytest

from ranker.agent.schemas import (
    CACHE_MIN_DEFAULT_TOKENS,
    CACHE_PREFIX_TARGET_TOKENS,
    TOOL_SPECS,
    GetJobDetailsArgs,
    SaveJobArgs,
    SearchJobsArgs,
    UpdatePreferencesArgs,
    cache_min_tokens,
    load_system_prompt,
    static_prefix_estimate,
)
from ranker.llm.errors import LLMOutputInvalid
from ranker.llm.schemas import StructuredPref, lint_schema
from ranker.services.profile_models import Preferences

FORBIDDEN_KEYS = {"user_id", "owner", "guest_id"}


def _keys(node: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(node, dict):
        for k, v in node.items():  # pyright: ignore[reportUnknownVariableType]
            out.add(str(k))  # pyright: ignore[reportUnknownArgumentType]
            out |= _keys(v)
    elif isinstance(node, list):
        for v in node:  # pyright: ignore[reportUnknownVariableType]
            out |= _keys(v)
    return out


def test_tool_specs_order_and_strict() -> None:
    assert [t["name"] for t in TOOL_SPECS] == [
        "search_jobs",
        "get_job_details",
        "update_preferences",
        "save_job",
    ]
    assert all(t["strict"] is True for t in TOOL_SPECS)


def test_schema_has_no_owner_property() -> None:
    for tool in TOOL_SPECS:
        assert not _keys(tool["input_schema"]) & FORBIDDEN_KEYS, tool["name"]


@pytest.mark.parametrize(
    "model", [SearchJobsArgs, GetJobDetailsArgs, UpdatePreferencesArgs, SaveJobArgs, StructuredPref]
)
def test_schema_lint_clean(model: type[Any]) -> None:
    assert lint_schema(model) == []


def test_structured_pref_mirrors_preferences() -> None:
    assert set(StructuredPref.model_fields) == set(Preferences.model_fields)


def test_search_bounds() -> None:
    assert SearchJobsArgs(query="python").validate_bounds().limit == 10
    assert SearchJobsArgs(query="python", limit=20).validate_bounds().limit == 20
    for bad in (0, 21):
        with pytest.raises(LLMOutputInvalid):
            SearchJobsArgs(query="python", limit=bad).validate_bounds()
    with pytest.raises(LLMOutputInvalid):
        GetJobDetailsArgs(job_id=0).validate_bounds()
    with pytest.raises(LLMOutputInvalid):
        SaveJobArgs(job_id=-3).validate_bounds()


def test_static_prefix_clears_cache_target() -> None:
    est = static_prefix_estimate(TOOL_SPECS, load_system_prompt())
    assert CACHE_PREFIX_TARGET_TOKENS == 1536
    assert est >= 1536
    assert load_system_prompt().splitlines()[0].startswith("prompt_version: agent-v1")


def test_unknown_model_uses_conservative_minimum() -> None:
    assert cache_min_tokens("some-other-model") == CACHE_MIN_DEFAULT_TOKENS == 4096
    assert cache_min_tokens("claude-sonnet-5-5") <= CACHE_PREFIX_TARGET_TOKENS
