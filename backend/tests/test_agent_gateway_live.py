"""Opt-in live prompt-cache probe. Deselected by default (marker ``llm``).

Run: ``uv run pytest -m llm tests/test_agent_gateway_live.py`` with ANTHROPIC_API_KEY set, or
with only OPENROUTER_API_KEY set to probe OpenRouter (model OPENROUTER_AGENT_MODEL, a paid slug).
Cost-bounded: two calls, max_tokens 64.
"""

import os

import pytest
from pydantic import SecretStr

from ranker.agent.schemas import TOOL_SPECS, load_system_prompt
from ranker.llm.providers import MessageParam, Provider, UsageEvent
from ranker.llm.providers.anthropic import AnthropicProvider
from ranker.llm.providers.openrouter import OpenRouterProvider
from ranker.settings import get_settings

pytestmark = pytest.mark.llm


async def _usage(provider: Provider, model: str) -> UsageEvent:
    system = [
        {
            "type": "text",
            "text": load_system_prompt(),
            "cache_control": {"type": "ephemeral"},
        }
    ]
    messages: list[MessageParam] = [{"role": "user", "content": "Reply with the word ok."}]
    last = UsageEvent(0, 0, 0, 0)
    async for ev in provider.stream_round(
        model=model, system=system, tools=list(TOOL_SPECS), messages=messages, max_tokens=64
    ):
        if isinstance(ev, UsageEvent):
            last = ev
    return last


async def test_cold_then_warm_cache() -> None:
    settings = get_settings()
    provider: Provider
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")
    if anthropic_key:
        provider = AnthropicProvider(SecretStr(anthropic_key), 30.0)
        model = settings.llm_model_agent
    elif openrouter_key:
        provider = OpenRouterProvider(SecretStr(openrouter_key), 30.0, settings.openrouter_base_url)
        model = settings.openrouter_agent_model
    else:
        pytest.skip("neither ANTHROPIC_API_KEY nor OPENROUTER_API_KEY is set")
    cold = await _usage(provider, model)
    warm = await _usage(provider, model)
    assert warm.cache_read_tokens > 0, (
        f"prompt caching did not activate for {model}: cold={cold} warm={warm}"
    )
