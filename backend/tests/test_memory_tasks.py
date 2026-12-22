"""Typed memory extraction, private LLM calls and the bounded agent context."""

import json

import httpx
import pytest
import respx
from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.llm.client import LLMGateway
from ranker.llm.errors import LLMUnavailable
from ranker.llm.providers.openrouter import OpenRouterProvider
from ranker.settings import get_settings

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
