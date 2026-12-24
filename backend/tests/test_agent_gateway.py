"""Agent tool schemas, cache-eligible prefix and the streaming run_tools primitive."""

import json
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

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
from ranker.llm.client import LLMGateway, RoundEnd, StreamItem, TextDelta, ToolCall
from ranker.llm.errors import BudgetExceeded, LLMOutputInvalid, LLMUnavailable
from ranker.llm.providers import (
    BlockDelta,
    BlockStart,
    BlockStop,
    MessageEnd,
    MessageParam,
    StreamEvent,
    UsageEvent,
)
from ranker.llm.providers.fake import FakeProvider
from ranker.llm.schemas import StructuredPref, lint_schema
from ranker.services.profile_models import Preferences
from ranker.settings import get_settings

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
        "compare_jobs",
        "get_saved_jobs",
        "get_recommendations",
        "update_profile",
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


# ---- run_tools (streaming, per-round reservation) ----


USAGE = UsageEvent(1000, 200, 300, 50)


def _tool_round(chunks: list[str], *, stop: bool = True, end: bool = True) -> list[StreamEvent]:
    ev: list[StreamEvent] = [
        UsageEvent(1000, 1, 300, 50),
        BlockStart(0, {"type": "thinking", "thinking": "", "signature": ""}),
        BlockDelta(0, "thinking", "secret plan"),
        BlockDelta(0, "signature", "sig-1"),
        BlockStop(0),
        BlockStart(1, {"type": "text", "text": ""}),
        BlockDelta(1, "text", "Looking"),
        BlockStop(1),
        BlockStart(2, {"type": "tool_use", "id": "tu_1", "name": "search_jobs", "input": {}}),
        *[BlockDelta(2, "input_json", c) for c in chunks],
    ]
    if stop:
        ev.append(BlockStop(2))
    if end:
        ev += [USAGE, MessageEnd("tool_use")]
    return ev


def _gw(engine: AsyncEngine, fake: FakeProvider, **kw: object) -> LLMGateway:
    return LLMGateway(engine, get_settings().model_copy(update=kw), fake)


async def _run(gw: LLMGateway) -> list[StreamItem]:
    msgs: list[MessageParam] = [{"role": "user", "content": "hi"}]
    return [
        i
        async for i in gw.run_tools(
            purpose="agent_turn",
            system_static="STATIC",
            system_private="PRIVATE",
            tools=TOOL_SPECS,
            messages=msgs,
            max_tokens=500,
            est_input_tokens=2000,
            user_id=None,
        )
    ]


async def _llm_rows(engine: AsyncEngine) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        res = await conn.execute(text("SELECT * FROM llm_calls ORDER BY id"))
        return [dict(r._mapping) for r in res]  # pyright: ignore[reportPrivateUsage]


CHUNKS = ['{"que', 'ry": "py', 'thon", "fil', 'ters": null, ', '"limit": 5}']


@pytest.mark.usefixtures("clean_db")
async def test_request_shape_and_partial_json(engine: AsyncEngine) -> None:
    fake = FakeProvider()
    fake.rounds.append(_tool_round(CHUNKS))
    items = await _run(_gw(engine, fake))
    req = fake.requests[0]
    assert req["stream"] is True
    assert req["tools"] == list(TOOL_SPECS)
    assert req["thinking"] == {"type": "between_tools"}
    assert req["output_config"] == {"effort": "medium"}
    assert req["system"][0] == {
        "type": "text",
        "text": "STATIC",
        "cache_control": {"type": "ephemeral"},
    }
    assert req["system"][1] == {"type": "text", "text": "PRIVATE"}
    assert not {"temperature", "top_p", "top_k"} & set(req)
    calls = [i for i in items if isinstance(i, ToolCall)]
    assert len(calls) == 1 and calls[0].input == json.loads("".join(CHUNKS))
    assert [i.text for i in items if isinstance(i, TextDelta)] == ["Looking"]
    end = items[-1]
    assert isinstance(end, RoundEnd)
    # Thinking (with signature) is returned unchanged, never yielded as text.
    assert end.assistant_content[0]["signature"] == "sig-1"
    assert end.assistant_content[0]["thinking"] == "secret plan"
    assert "secret plan" not in str([i for i in items if not isinstance(i, RoundEnd)])
    assert end.assistant_content[2]["input"]["query"] == "python"
    rows = await _llm_rows(engine)
    assert len(rows) == 1 and rows[0]["success"] is True
    assert (rows[0]["cache_read_tokens"], rows[0]["cache_write_tokens"]) == (300, 50)
    # 1000*2 + 200*10 + 50*2.5 + 300*0.1 = 4155 / 1e6
    assert float(rows[0]["cost_usd"]) == pytest.approx(0.004155)


@pytest.mark.usefixtures("clean_db")
async def test_incomplete_tool_json_never_executes(engine: AsyncEngine) -> None:
    fake = FakeProvider()
    fake.rounds.append(_tool_round(CHUNKS[:3], stop=False, end=False))
    seen: list[StreamItem] = []
    msgs: list[MessageParam] = [{"role": "user", "content": "hi"}]
    with pytest.raises(LLMOutputInvalid):
        async for item in _gw(engine, fake).run_tools(
            purpose="agent_turn",
            system_static="S",
            system_private="",
            tools=TOOL_SPECS,
            messages=msgs,
            max_tokens=500,
            est_input_tokens=2000,
            user_id=None,
        ):
            seen.append(item)
    assert not [i for i in seen if isinstance(i, ToolCall)]
    rows = await _llm_rows(engine)
    assert len(rows) == 1 and rows[0]["error"] == "LLMOutputInvalid"


@pytest.mark.usefixtures("clean_db")
async def test_invalid_json_at_stop_raises(engine: AsyncEngine) -> None:
    fake = FakeProvider()
    fake.rounds.append(_tool_round(['{"query": ']))
    with pytest.raises(LLMOutputInvalid):
        await _run(_gw(engine, fake))


@pytest.mark.usefixtures("clean_db")
async def test_full_budget_sends_no_request(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO llm_calls (purpose, model, cost_usd, success, created_at) "
                "VALUES ('x','m',5,true,now())"
            )
        )
    fake = FakeProvider()
    fake.rounds.append(_tool_round(CHUNKS))
    with pytest.raises(BudgetExceeded):
        await _run(_gw(engine, fake, llm_monthly_budget_usd=5.0))
    assert fake.requests == []


@pytest.mark.usefixtures("clean_db")
async def test_round_two_budget_refusal_sends_one_request(engine: AsyncEngine) -> None:
    fake = FakeProvider()
    fake.rounds.append(_tool_round(CHUNKS))
    fake.rounds.append(_tool_round(CHUNKS))
    # Worst case per round = 2000*2 + 500*10 = 0.009. Round 1 settles at 0.004155, so
    # 0.004155 + 0.009 > 0.012 and round 2 is refused.
    gw = _gw(engine, fake, llm_monthly_budget_usd=0.012)
    await _run(gw)
    with pytest.raises(BudgetExceeded):
        await _run(gw)
    assert len(fake.requests) == 1
    rows = await _llm_rows(engine)
    assert sum(1 for r in rows if r["success"]) == 1
    assert not [r for r in rows if r["error"] == "pending"]


@pytest.mark.usefixtures("clean_db")
async def test_cancel_mid_stream_settles_once(engine: AsyncEngine) -> None:
    fake = FakeProvider()
    fake.rounds.append(_tool_round(CHUNKS, stop=False, end=False))
    gen = _gw(engine, fake).run_tools(
        purpose="agent_turn",
        system_static="S",
        system_private="",
        tools=TOOL_SPECS,
        messages=[{"role": "user", "content": "hi"}],
        max_tokens=500,
        est_input_tokens=2000,
        user_id=None,
    )
    first = await anext(gen)
    assert isinstance(first, TextDelta)
    await gen.aclose()
    rows = await _llm_rows(engine)
    assert len(rows) == 1
    assert rows[0]["error"] == "Cancelled" and rows[0]["input_tokens"] == 1000
    # Reserved worst case: 2000*2 + 500*10 per million. The partial usage alone is less.
    assert rows[0]["cost_usd"] >= Decimal("0.009")


@pytest.mark.usefixtures("clean_db")
async def test_unsupported_model_fails_before_sending(engine: AsyncEngine) -> None:
    fake = FakeProvider()
    fake.agent_stream_supported = False
    with pytest.raises(LLMUnavailable):
        await _run(_gw(engine, fake))
    assert fake.requests == [] and await _llm_rows(engine) == []


@pytest.mark.usefixtures("clean_db")
async def test_default_suite_never_builds_anthropic_client(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    import anthropic

    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("Anthropic client constructed in the default suite")

    monkeypatch.setattr(anthropic, "AsyncAnthropic", boom)
    fake = FakeProvider()
    fake.rounds.append(_tool_round(CHUNKS))
    await _run(_gw(engine, fake))
