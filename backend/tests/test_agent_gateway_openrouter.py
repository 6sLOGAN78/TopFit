"""Agent streaming over OpenRouter's Anthropic-compatible /messages endpoint (mocked HTTP)."""

import json
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx
import structlog
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.agent.schemas import TOOL_SPECS
from ranker.llm.client import LLMGateway, RoundEnd, StreamItem, TextDelta, ToolCall
from ranker.llm.errors import BudgetExceeded, LLMAuthError, LLMOutputInvalid, LLMUnavailable
from ranker.llm.providers import MessageParam, openrouter
from ranker.llm.providers.openrouter import OpenRouterProvider
from ranker.settings import get_settings

URL = "https://openrouter.ai/api/v1/messages"
KEY = "sk-or-canary-0a1b2c3d4e5f"
SECRET = "super-secret-user-chat-text"
MODEL = "anthropic/claude-sonnet-5.5"


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    delays: list[float] = []

    async def fake_sleep(s: float) -> None:
        delays.append(s)

    monkeypatch.setattr(openrouter.asyncio, "sleep", fake_sleep)
    return delays


def sse(events: list[dict[str, Any]], *, comment: bool = True) -> bytes:
    out = ": OPENROUTER PROCESSING\n\n" if comment else ""
    for e in events:
        out += f"event: {e['type']}\ndata: {json.dumps(e)}\n\n"
    return out.encode()


def start(cost: float | None = None) -> dict[str, Any]:
    usage: dict[str, Any] = {
        "input_tokens": 1000,
        "output_tokens": 1,
        "cache_read_input_tokens": 300,
        "cache_creation_input_tokens": 50,
    }
    if cost is not None:
        usage["cost"] = cost
    return {"type": "message_start", "message": {"id": "m", "usage": usage}}


def end(stop: str = "end_turn") -> list[dict[str, Any]]:
    return [
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop},
            "usage": {"input_tokens": None, "output_tokens": 200},
        },
        {"type": "message_stop"},
    ]


def text_events(*parts: str) -> list[dict[str, Any]]:
    return [
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        *(
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": p},
            }
            for p in parts
        ),
        {"type": "content_block_stop", "index": 0},
    ]


def tool_events(chunks: list[str], *, stop: bool = True) -> list[dict[str, Any]]:
    ev: list[dict[str, Any]] = [
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "thinking", "thinking": "", "signature": ""},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "thinking_delta", "thinking": "secret plan"},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "signature_delta", "signature": "sig-1"},
        },
        {"type": "content_block_stop", "index": 0},
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {"type": "tool_use", "id": "tu_1", "name": "search_jobs", "input": {}},
        },
        *(
            {
                "type": "content_block_delta",
                "index": 1,
                "delta": {"type": "input_json_delta", "partial_json": c},
            }
            for c in chunks
        ),
    ]
    if stop:
        ev.append({"type": "content_block_stop", "index": 1})
    return ev


CHUNKS = ['{"que', 'ry": "py', 'thon", "fil', 'ters": null, ', '"limit": 5}']


def _gw(engine: AsyncEngine, **kw: object) -> LLMGateway:
    settings = get_settings().model_copy(
        update={"llm_provider": "openrouter", "openrouter_api_key": SecretStr(KEY), **kw}
    )
    return LLMGateway(engine, settings, OpenRouterProvider(SecretStr(KEY), 5.0, retries=2))


def _round(gw: LLMGateway) -> AsyncIterator[StreamItem]:
    msgs: list[MessageParam] = [{"role": "user", "content": SECRET}]
    return gw.run_tools(
        purpose="agent_turn",
        system_static="STATIC",
        system_private="PRIVATE",
        tools=TOOL_SPECS,
        messages=msgs,
        max_tokens=500,
        est_input_tokens=2000,
        user_id=None,
    )


async def _all(gw: LLMGateway) -> list[StreamItem]:
    return [i async for i in _round(gw)]


async def _rows(engine: AsyncEngine) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        res = await conn.execute(text("SELECT * FROM llm_calls ORDER BY id"))
        return [dict(r._mapping) for r in res]  # pyright: ignore[reportPrivateUsage]


def _body(route: respx.Route, n: int = 0) -> dict[str, Any]:
    return json.loads(route.calls[n].request.content)


def _ok(events: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(200, content=sse(events))


class _DropStream(httpx.AsyncByteStream):
    def __init__(self, head: bytes) -> None:
        self.head = head

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.head
        raise httpx.ReadError("connection reset")


@pytest.mark.usefixtures("clean_db")
async def test_text_stream_request_privacy_and_cache(engine: AsyncEngine) -> None:
    with respx.mock:
        route = respx.post(URL).mock(return_value=_ok([start(), *text_events("Hel", "lo"), *end()]))
        items = await _all(_gw(engine))
    assert [i.text for i in items if isinstance(i, TextDelta)] == ["Hel", "lo"]
    done = items[-1]
    assert isinstance(done, RoundEnd) and done.stop_reason == "end_turn"
    assert done.assistant_content == [{"type": "text", "text": "Hello"}]
    body = _body(route)
    assert body["model"] == MODEL and body["stream"] is True
    assert body["provider"] == {"data_collection": "deny"}
    assert body["system"][0] == {
        "type": "text",
        "text": "STATIC",
        "cache_control": {"type": "ephemeral"},
    }
    assert "cache_control" not in body["system"][1]
    assert body["tools"] == list(TOOL_SPECS)
    assert body["thinking"] == {"type": "between_tools"}
    assert not {"temperature", "top_p", "top_k"} & set(body)
    assert route.calls[0].request.headers["authorization"] == f"Bearer {KEY}"


@pytest.mark.usefixtures("clean_db")
async def test_tool_call_split_across_chunks_and_token_priced_settlement(
    engine: AsyncEngine,
) -> None:
    with respx.mock:
        respx.post(URL).mock(return_value=_ok([start(), *tool_events(CHUNKS), *end("tool_use")]))
        items = await _all(_gw(engine))
    calls = [i for i in items if isinstance(i, ToolCall)]
    assert len(calls) == 1 and calls[0].input == json.loads("".join(CHUNKS))
    done = items[-1]
    assert isinstance(done, RoundEnd) and done.stop_reason == "tool_use"
    assert done.assistant_content[0]["thinking"] == "secret plan"
    assert done.assistant_content[0]["signature"] == "sig-1"
    assert "secret plan" not in str([i for i in items if not isinstance(i, RoundEnd)])
    assert (done.usage.input_tokens, done.usage.output_tokens) == (1000, 200)
    assert (done.usage.cache_read_tokens, done.usage.cache_write_tokens) == (300, 50)
    rows = await _rows(engine)
    assert len(rows) == 1 and rows[0]["success"] is True
    assert (rows[0]["cache_read_tokens"], rows[0]["cache_write_tokens"]) == (300, 50)
    # No reported cost: 1000*2 + 200*10 + 50*2.5 + 300*0.1 = 4155 / 1e6
    assert rows[0]["cost_usd"] == Decimal("0.004155")


@pytest.mark.usefixtures("clean_db")
async def test_reported_cost_settles_when_higher(engine: AsyncEngine) -> None:
    with respx.mock:
        respx.post(URL).mock(return_value=_ok([start(0.0123), *text_events("x"), *end()]))
        await _all(_gw(engine))
    assert (await _rows(engine))[0]["cost_usd"] == Decimal("0.0123")


@pytest.mark.usefixtures("clean_db")
async def test_malformed_tool_json_never_executes(engine: AsyncEngine) -> None:
    with respx.mock:
        respx.post(URL).mock(
            return_value=_ok([start(), *tool_events(['{"query": ']), *end("tool_use")])
        )
        seen: list[StreamItem] = []
        with pytest.raises(LLMOutputInvalid):
            async for item in _round(_gw(engine)):
                seen.append(item)
    assert not [i for i in seen if isinstance(i, ToolCall)]
    rows = await _rows(engine)
    assert len(rows) == 1 and rows[0]["error"] == "LLMOutputInvalid"


@pytest.mark.usefixtures("clean_db")
async def test_truncated_stream_is_invalid_not_executed(engine: AsyncEngine) -> None:
    with respx.mock:
        respx.post(URL).mock(return_value=_ok([start(), *tool_events(CHUNKS[:3], stop=False)]))
        with pytest.raises(LLMOutputInvalid):
            await _all(_gw(engine))
    assert not [r for r in await _rows(engine) if r["error"] == "pending"]


@pytest.mark.usefixtures("clean_db")
async def test_mid_stream_error_event_maps_to_unavailable(engine: AsyncEngine) -> None:
    err = {
        "type": "error",
        "error": {"type": "overloaded_error", "error_type": "provider_overloaded", "message": "x"},
    }
    with respx.mock:
        respx.post(URL).mock(return_value=_ok([start(), *text_events("par"), err]))
        with pytest.raises(LLMUnavailable):
            await _all(_gw(engine))
    rows = await _rows(engine)
    assert len(rows) == 1 and rows[0]["error"] == "LLMUnavailable"
    assert rows[0]["input_tokens"] == 1000  # usage seen before the error is recorded
    # Unfinished round: at least the reserve (2000*2 + 500*10 = 0.009), not the partial usage.
    assert rows[0]["cost_usd"] == Decimal("0.009")


@pytest.mark.usefixtures("clean_db")
async def test_connection_drop_mid_stream_maps_to_unavailable(engine: AsyncEngine) -> None:
    head = sse([start(), *text_events("par")])
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(200, stream=_DropStream(head)))
        with pytest.raises(LLMUnavailable):
            await _all(_gw(engine))
    assert not [r for r in await _rows(engine) if r["error"] == "pending"]


@pytest.mark.usefixtures("clean_db")
async def test_retries_429_then_succeeds_and_gives_up_on_5xx(engine: AsyncEngine) -> None:
    with respx.mock:
        route = respx.post(URL).mock(
            side_effect=[httpx.Response(429), _ok([start(), *text_events("ok"), *end()])]
        )
        await _all(_gw(engine))
        assert route.call_count == 2
    with respx.mock:
        route = respx.post(URL).mock(return_value=httpx.Response(503))
        with pytest.raises(LLMUnavailable):
            await _all(_gw(engine))
        assert route.call_count == 3
    assert not [r for r in await _rows(engine) if r["error"] == "pending"]


@pytest.mark.usefixtures("clean_db")
async def test_auth_failure_maps_to_auth_error(engine: AsyncEngine) -> None:
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(401))
        with pytest.raises(LLMAuthError):
            await _all(_gw(engine))


@pytest.mark.usefixtures("clean_db")
async def test_free_model_refused_before_any_request(engine: AsyncEngine) -> None:
    with respx.mock:
        route = respx.post(URL).mock(return_value=_ok([start(), *end()]))
        with pytest.raises(LLMUnavailable):
            await _all(_gw(engine, openrouter_agent_model="nvidia/some-model:free"))
        assert route.call_count == 0
    assert await _rows(engine) == []


@pytest.mark.usefixtures("clean_db")
async def test_default_chat_model_is_paid_and_other_tiers_unchanged(engine: AsyncEngine) -> None:
    settings = get_settings()
    assert not settings.openrouter_agent_model.endswith(":free")
    gw = _gw(engine)
    assert gw.model_for_provider(None, "fast") == settings.openrouter_model
    assert gw.model_for_provider(None, "agent") == settings.openrouter_model


@pytest.mark.usefixtures("clean_db")
async def test_full_budget_sends_no_request(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO llm_calls (purpose, model, cost_usd, success, created_at) "
                "VALUES ('x','m',5,true,now())"
            )
        )
    with respx.mock:
        route = respx.post(URL).mock(return_value=_ok([start(), *end()]))
        with pytest.raises(BudgetExceeded):
            await _all(_gw(engine, llm_monthly_budget_usd=5.0))
        assert route.call_count == 0


@pytest.mark.usefixtures("clean_db")
async def test_cancellation_settles_once(engine: AsyncEngine) -> None:
    with respx.mock:
        respx.post(URL).mock(return_value=_ok([start(), *text_events("a", "b"), *end()]))
        gen = _round(_gw(engine))
        assert isinstance(await anext(gen), TextDelta)
        await gen.aclose()  # pyright: ignore[reportAttributeAccessIssue]
    rows = await _rows(engine)
    assert len(rows) == 1
    assert rows[0]["error"] == "Cancelled" and rows[0]["input_tokens"] == 1000
    assert rows[0]["cost_usd"] == Decimal("0.009")


@pytest.mark.usefixtures("clean_db")
async def test_no_message_content_in_logs(engine: AsyncEngine) -> None:
    with respx.mock, structlog.testing.capture_logs() as logs:
        respx.post(URL).mock(return_value=_ok([start(), *text_events("hi"), *end()]))
        await _all(_gw(engine))
    assert logs and SECRET not in str(logs) and KEY not in str(logs)


@pytest.mark.usefixtures("clean_db")
async def test_thinking_blocks_go_back_unchanged_in_next_round(engine: AsyncEngine) -> None:
    with respx.mock:
        route = respx.post(URL).mock(
            side_effect=[
                _ok([start(), *tool_events(CHUNKS), *end("tool_use")]),
                _ok([start(), *text_events("done"), *end()]),
            ]
        )
        gw = _gw(engine)
        first = (await _all(gw))[-1]
        assert isinstance(first, RoundEnd)
        messages: list[MessageParam] = [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": first.assistant_content},
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "tu_1", "content": "none"}],
            },
        ]
        async for _ in gw.run_tools(
            purpose="agent_turn",
            system_static="STATIC",
            system_private="",
            tools=TOOL_SPECS,
            messages=messages,
            max_tokens=500,
            est_input_tokens=2000,
            user_id=None,
        ):
            pass
    sent = _body(route, 1)["messages"][1]["content"]
    assert sent[0] == {"type": "thinking", "thinking": "secret plan", "signature": "sig-1"}
    assert sent[1]["type"] == "tool_use" and sent[1]["id"] == "tu_1"


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize(
    "bad",
    [
        b'data: {"type": "content_block_delta", "ind\n\n',
        b'data: {"error": {"code": 502, "message": "x"}}\n\n',
    ],
)
async def test_corrupt_or_bare_error_event_fails_the_round(engine: AsyncEngine, bad: bytes) -> None:
    body = sse([start(), *tool_events(CHUNKS, stop=False)]) + bad
    with respx.mock:
        respx.post(URL).mock(return_value=httpx.Response(200, content=body))
        with pytest.raises((LLMOutputInvalid, LLMUnavailable)):
            await _all(_gw(engine))
    rows = await _rows(engine)
    assert len(rows) == 1 and rows[0]["error"] != "pending"


@pytest.mark.usefixtures("clean_db")
async def test_out_of_credits_is_unavailable_and_not_billed(engine: AsyncEngine) -> None:
    with respx.mock:
        route = respx.post(URL).mock(return_value=httpx.Response(402))
        with pytest.raises(LLMUnavailable):
            await _all(_gw(engine))
        assert route.call_count == 1
    assert (await _rows(engine))[0]["cost_usd"] == 0


def test_free_router_slugs_are_refused() -> None:
    provider = OpenRouterProvider(SecretStr(KEY), 5.0)
    assert not provider.supports_agent_stream("openrouter/free")
    assert not provider.supports_agent_stream("a/b:free")
    assert provider.supports_agent_stream(MODEL)
