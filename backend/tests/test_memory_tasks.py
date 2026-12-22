"""Typed memory extraction, private LLM calls and the bounded agent context."""

import json
from collections.abc import Callable
from typing import Any, get_args
from uuid import UUID, uuid4

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from structlog.testing import capture_logs

from ranker.llm.client import LLMGateway
from ranker.llm.errors import LLMUnavailable
from ranker.llm.providers import MessageParam
from ranker.llm.providers.fake import FakeProvider
from ranker.llm.providers.openrouter import OpenRouterProvider
from ranker.llm.schemas import StructuredPref, lint_schema
from ranker.services import conversations, erasure, memory, memory_extraction, recommendations
from ranker.services.memory_extraction import MemoryExtraction, MemoryOp
from ranker.settings import get_settings
from ranker.tasks import queue
from ranker.tasks.handlers import build_handlers
from tests.test_memory_effects import add, approve, forget

CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
PAID = "anthropic/claude-haiku-5.5"


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str


def openrouter_gateway(engine: AsyncEngine, model: str) -> LLMGateway:
    settings = get_settings().model_copy(
        update={"llm_provider": "openrouter", "openrouter_model": model}
    )
    return LLMGateway(engine, settings, OpenRouterProvider(SecretStr("sk-test"), 5.0))


async def call(gateway: LLMGateway, *, private: bool) -> _Out:
    return await gateway.structured(
        purpose="conversation_summary",
        tier="fast",
        schema=_Out,
        system="system",
        messages=[{"role": "user", "content": "PRIVATE-CHAT-TEXT"}],
        max_tokens=50,
        est_input_tokens=50,
        private=private,
    )


def reply(model: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": model,
            "choices": [{"message": {"content": '{"summary":"ok"}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 5},
        },
    )


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize("model", ["vendor/model:free", "openrouter/free"])
async def test_private_call_refuses_free_model_before_any_request(
    model: str, engine: AsyncEngine
) -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.post(CHAT_URL).mock(return_value=reply(model))
        with pytest.raises(LLMUnavailable):
            await call(openrouter_gateway(engine, model), private=True)
        assert not route.called
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM llm_calls")) == 0


@pytest.mark.usefixtures("clean_db")
async def test_private_call_denies_data_collection(engine: AsyncEngine) -> None:
    with respx.mock as router:
        route = router.post(CHAT_URL).mock(return_value=reply(PAID))
        await call(openrouter_gateway(engine, PAID), private=True)
    assert json.loads(route.calls.last.request.content)["provider"] == {"data_collection": "deny"}


@pytest.mark.usefixtures("clean_db")
async def test_non_private_call_is_unchanged_on_free_model(engine: AsyncEngine) -> None:
    with respx.mock as router:
        route = router.post(CHAT_URL).mock(return_value=reply("vendor/model:free"))
        await call(openrouter_gateway(engine, "vendor/model:free"), private=False)
    assert "provider" not in json.loads(route.calls.last.request.content)


@pytest.mark.usefixtures("clean_db")
async def test_private_call_refuses_an_extra_provider(engine: AsyncEngine) -> None:
    gateway = openrouter_gateway(engine, PAID)
    with pytest.raises(LLMUnavailable):
        await gateway.structured(
            purpose="memory_extract",
            tier="fast",
            schema=_Out,
            system="s",
            messages=[{"role": "user", "content": "x"}],
            max_tokens=5,
            est_input_tokens=5,
            provider="jev",
            private=True,
        )


def pref(**values: Any) -> StructuredPref:
    empty: dict[str, Any] = {f: [] for f in StructuredPref.model_fields}
    empty["min_salary_inr_annual"] = None
    return StructuredPref.model_validate({**empty, **values})


def op(
    content: str = "No fintech",
    structured: StructuredPref | None = None,
    kind: str = "dislike",
    action: str = "add",
    memory_id: int | None = None,
) -> MemoryOp:
    return MemoryOp.model_validate(
        {
            "op": action,
            "memory_id": memory_id,
            "kind": kind,
            "content": content,
            "structured": structured,
        }
    )


def found(*ops: MemoryOp, patch: StructuredPref | None = None) -> MemoryExtraction:
    return MemoryExtraction(ops=list(ops), preference_patch=patch)


NO_FINTECH = found(op(structured=pref(exclude_industries=["fintech"])))


def fake(responses: dict[str, Any]) -> FakeProvider:
    return FakeProvider(responses)


def gateway_for(engine: AsyncEngine, provider: FakeProvider) -> LLMGateway:
    return LLMGateway(engine, get_settings(), provider)


def returning(value: BaseModel) -> Callable[[list[MessageParam]], BaseModel]:
    return lambda _messages: value


async def say(
    engine: AsyncEngine,
    owner: UUID,
    content: str,
    conversation_id: UUID | None = None,
    role: Any = "user",
    **kw: Any,
) -> tuple[UUID, int]:
    async with engine.begin() as conn:
        cid = conversation_id or await conversations.create_conversation(conn, owner)
        mid = await conversations.append_message(
            conn, owner, cid, role=role, content=content, turn_key=None, **kw
        )
    return cid, mid


async def extract(engine: AsyncEngine, owner: UUID, message_id: int, result: Any) -> int:
    responder = result if isinstance(result, Exception) or callable(result) else returning(result)
    gateway = gateway_for(engine, fake({"MemoryExtraction": responder}))
    return await memory_extraction.extract_and_apply(
        engine, gateway, get_settings(), owner, message_id
    )


async def scalar(engine: AsyncEngine, sql: str) -> Any:
    async with engine.connect() as conn:
        return await conn.scalar(text(sql))


async def counts(engine: AsyncEngine) -> tuple[int, int]:
    return (
        await scalar(engine, "SELECT count(*) FROM user_memories"),
        await scalar(engine, "SELECT count(*) FROM memory_effects"),
    )


def test_extraction_schema_is_typed_and_lint_clean() -> None:
    assert lint_schema(MemoryExtraction) == []
    for model in (MemoryOp, MemoryExtraction):
        for field in model.model_fields.values():
            types = (field.annotation, *get_args(field.annotation))
            assert not any(t is dict or getattr(t, "__origin__", None) is dict for t in types)


@pytest.mark.usefixtures("clean_db")
async def test_extract_stores_typed_attributed_memory(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    _, mid = await say(engine, owner, "No fintech please")
    provider = fake({"MemoryExtraction": returning(NO_FINTECH)})
    with capture_logs() as logs:
        added = await memory_extraction.extract_and_apply(
            engine, gateway_for(engine, provider), get_settings(), owner, mid
        )
    assert added == 1
    assert provider.calls[0]["private"] is True
    assert provider.calls[0]["messages"] == [{"role": "user", "content": "No fintech please"}]
    assert "fintech" not in str(logs).lower()
    async with engine.connect() as conn:
        row = (await conn.execute(text("SELECT * FROM user_memories"))).mappings().one()
        effect = (await conn.execute(text("SELECT field,value_text FROM memory_effects"))).one()
    assert (row["source_message_id"], row["kind"], row["content"]) == (mid, "dislike", "No fintech")
    assert tuple(effect) == ("exclude_industries", "fintech")


@pytest.mark.usefixtures("clean_db")
async def test_extract_replay_with_different_wording_writes_nothing(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    _, mid = await say(engine, owner, "No fintech please")
    assert await extract(engine, owner, mid, NO_FINTECH) == 1
    again = found(op("Avoids fintech companies", pref(exclude_industries=["fintech"])))
    assert await extract(engine, owner, mid, NO_FINTECH) == 0
    assert await extract(engine, owner, mid, again) == 0
    assert await counts(engine) == (1, 1)


@pytest.mark.usefixtures("clean_db")
async def test_extract_replay_after_deleting_the_memory_writes_nothing(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    _, mid = await say(engine, owner, "No fintech please")
    await extract(engine, owner, mid, NO_FINTECH)
    await forget(engine, owner, await scalar(engine, "SELECT id FROM user_memories"))
    assert await extract(engine, owner, mid, found(op("Reworded"))) == 0
    assert await counts(engine) == (0, 0)


async def _tool_memory(engine: AsyncEngine, owner: UUID, message_id: int) -> int:
    """A memory another writer (the chat tool) attributed to the same message."""
    async with engine.begin() as conn:
        memory_id = await memory.add_memory(
            conn,
            owner,
            kind="preference",
            content="tool memory",
            source_message_id=message_id,
            source_key=str(uuid4()),
            effects=[],
        )
    assert memory_id is not None
    return memory_id


@pytest.mark.usefixtures("clean_db")
async def test_extract_delayed_past_deletion_writes_nothing(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    _, mid = await say(engine, owner, "No fintech please")
    await forget(engine, owner, await _tool_memory(engine, owner, mid))
    assert await extract(engine, owner, mid, NO_FINTECH) == 0
    assert await counts(engine) == (0, 0)


@pytest.mark.usefixtures("clean_db")
async def test_extract_deletion_during_the_llm_call_writes_nothing(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    _, mid = await say(engine, owner, "No fintech please")
    tool_memory = await _tool_memory(engine, owner, mid)

    class Slow(FakeProvider):
        async def parse(self, **kwargs: Any) -> Any:
            await forget(engine, owner, tool_memory)
            return await super().parse(**kwargs)

    gateway = gateway_for(engine, Slow({"MemoryExtraction": returning(NO_FINTECH)}))
    added = await memory_extraction.extract_and_apply(
        engine, gateway, get_settings(), owner, mid
    )
    assert added == 0
    assert await counts(engine) == (0, 0)


@pytest.mark.usefixtures("clean_db")
async def test_extract_skips_erased_owner_missing_and_non_user_messages(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    other, _ = approve(client)
    cid, mid = await say(engine, owner, "No fintech please")
    _, assistant = await say(engine, owner, "Noted", cid, role="assistant")
    never = LookupError("the model must not be called")
    assert await extract(engine, owner, assistant, never) == 0
    assert await extract(engine, other, mid, never) == 0
    async with engine.begin() as conn:
        await conversations.delete_conversation(conn, owner, cid)
    assert await extract(engine, owner, mid, never) == 0
    _, mid = await say(engine, owner, "No fintech please")
    assert await erasure.erase(engine, owner, owner)
    assert await extract(engine, owner, mid, never) == 0
    assert await counts(engine) == (0, 0)


@pytest.mark.usefixtures("clean_db")
async def test_extract_erasure_during_the_llm_call_writes_nothing(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    _, mid = await say(engine, owner, "No fintech please")

    class Slow(FakeProvider):
        async def parse(self, **kwargs: Any) -> Any:
            assert await erasure.erase(engine, owner, owner)
            return await super().parse(**kwargs)

    gateway = gateway_for(engine, Slow({"MemoryExtraction": returning(NO_FINTECH)}))
    added = await memory_extraction.extract_and_apply(
        engine, gateway, get_settings(), owner, mid
    )
    assert added == 0
    assert await counts(engine) == (0, 0)
    assert await scalar(engine, "SELECT count(*) FROM memory_source_guards") == 0


@pytest.mark.usefixtures("clean_db")
async def test_extract_uncovered_patch_becomes_a_readable_memory(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    _, mid = await say(engine, owner, "No fintech, remote, Pune or Delhi, 10 LPA")
    result = found(
        op(structured=pref(exclude_industries=["fintech"], cities=["Pune"])),
        patch=pref(
            exclude_industries=["Fintech"],
            cities=["pune", "Delhi"],
            remote_types=["remote"],
            min_salary_inr_annual=1_000_000,
        ),
    )
    assert await extract(engine, owner, mid, result) == 2
    async with engine.connect() as conn:
        listed = await memory.list_memories(conn, owner)
    generated = next(m for m in listed if m.kind == "preference")
    assert "Prefers remote work" in generated.content
    assert "Delhi" in generated.content and "1000000" in generated.content
    assert {(e.field, e.value) for e in generated.effects} == {
        ("cities", "Delhi"),
        ("remote_types", "remote"),
        ("min_salary_inr_annual", 1_000_000),
    }


@pytest.mark.usefixtures("clean_db")
async def test_extract_update_and_delete_ops_are_ignored(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    existing = await add(engine, owner, ("cities", "Pune"))
    _, mid = await say(engine, owner, "Forget Pune")
    result = found(
        op("changed", action="update", memory_id=existing),
        op("gone", action="delete", memory_id=existing),
        op("   "),
        op("nul\x00byte"),
    )
    assert await extract(engine, owner, mid, result) == 1
    async with engine.connect() as conn:
        listed = await memory.list_memories(conn, owner)
    assert [m.content for m in listed] == ["nulbyte", "memory"]


@pytest.mark.usefixtures("clean_db")
async def test_cross_conversation_memory_changes_ranking_preferences_until_deleted(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    first, mid = await say(engine, owner, "No fintech please")
    second, _ = await say(engine, owner, "Show me backend roles")
    assert first != second
    before = (await recommendations.load_context(engine, owner, "fake")).prefs
    await extract(engine, owner, mid, NO_FINTECH)
    after = (await recommendations.load_context(engine, owner, "fake")).prefs
    assert after.exclude_industries == ["fintech"]
    await forget(engine, owner, await scalar(engine, "SELECT id FROM user_memories"))
    assert (await recommendations.load_context(engine, owner, "fake")).prefs == before


async def enqueue(engine: AsyncEngine, owner: UUID, message_id: int) -> queue.Task:
    async with engine.begin() as conn:
        await memory_extraction.enqueue_extraction(conn, owner, message_id)
    (task,) = await queue.claim(engine, "test")
    return task


@pytest.mark.usefixtures("clean_db")
async def test_extraction_task_payload_holds_ids_only(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    _, mid = await say(engine, owner, "No fintech please")
    async with engine.begin() as conn:
        await memory_extraction.enqueue_extraction(conn, owner, mid)
        await memory_extraction.enqueue_extraction(conn, owner, mid)
    async with engine.connect() as conn:
        row = (await conn.execute(text("SELECT payload,user_id,kind FROM tasks"))).one()
    assert set(row.payload) == {"owner", "message_id"}
    assert (row.user_id, row.kind) == (owner, "memory_extract")


@pytest.mark.usefixtures("clean_db")
async def test_extraction_over_budget_defers_without_writes(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    _, mid = await say(engine, owner, "No fintech please")
    task = await enqueue(engine, owner, mid)
    settings = get_settings().model_copy(update={"llm_monthly_budget_usd": 0.0})
    with pytest.raises(queue.TaskDeferred):
        await build_handlers(settings, engine)["memory_extract"](task)
    assert await counts(engine) == (0, 0)
    assert await scalar(engine, "SELECT content FROM messages") == "No fintech please"


@pytest.mark.usefixtures("clean_db")
async def test_extraction_on_a_free_model_defers_then_gives_up(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    _, mid = await say(engine, owner, "No fintech please")
    task = await enqueue(engine, owner, mid)
    settings = get_settings().model_copy(
        update={"llm_provider": "openrouter", "openrouter_api_key": SecretStr("sk-test")}
    )
    handler = build_handlers(settings, engine)["memory_extract"]
    with respx.mock(assert_all_called=False) as router:
        route = router.post(CHAT_URL)
        with pytest.raises(queue.TaskDeferred):
            await handler(task)
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE tasks SET created_at=now()-interval '8 days'"))
        await handler(task)
        assert not route.called
    assert await counts(engine) == (0, 0)
