"""A model that keeps failing is left alone for a while, then tested with one call."""

import asyncio
from collections.abc import AsyncGenerator
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.llm.breaker import Breaker
from ranker.llm.client import LLMGateway
from ranker.llm.errors import BudgetExceeded, LLMOutputInvalid, LLMPaused, LLMUnavailable
from ranker.llm.providers.fake import FakeProvider
from ranker.llm.schemas import JobEnrichment
from ranker.settings import get_settings


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def _call(breaker: Breaker, answered: bool | None, model: str = "m") -> None:
    with breaker.call(model) as attempt:
        attempt.answered = answered


def test_it_pauses_after_failures_in_a_row_and_tests_with_one_call() -> None:
    clock = Clock()
    breaker = Breaker(failures=3, pause=60, clock=clock)
    for answered in (False, False, True, False, False, None):  # never three in a row
        _call(breaker, answered)
    _call(breaker, False)
    with pytest.raises(LLMPaused):
        _call(breaker, True)
    _call(breaker, True, model="other")  # only the failing model is paused

    clock.now = 60
    with breaker.call("m") as attempt:
        with pytest.raises(LLMPaused):  # a second caller waits for the test
            _call(breaker, True)
        attempt.answered = False
    clock.now = 119
    with pytest.raises(LLMPaused):  # the failed test starts a new pause
        _call(breaker, True)
    clock.now = 120
    _call(breaker, True)
    _call(breaker, False)  # working again, and counting from zero
    _call(breaker, True)


def test_a_test_call_that_is_cancelled_lets_the_next_one_test() -> None:
    clock = Clock()
    breaker = Breaker(failures=1, pause=1, clock=clock)
    _call(breaker, False)
    clock.now = 1
    with pytest.raises(asyncio.CancelledError), breaker.call("m"):
        raise asyncio.CancelledError
    _call(breaker, True)


async def _ask(gateway: LLMGateway) -> None:
    await gateway.structured(
        purpose="job_enrich",
        tier="fast",
        schema=JobEnrichment,
        system="s",
        messages=[{"role": "user", "content": "x"}],
        max_tokens=100,
        est_input_tokens=100,
        private=False,
    )


async def _chat(gateway: LLMGateway) -> None:
    async for _ in gateway.run_tools(
        purpose="agent_turn",
        system_static="s",
        system_private="",
        tools=[],
        messages=[{"role": "user", "content": "x"}],
        max_tokens=100,
        est_input_tokens=100,
        user_id=None,
    ):
        pass


class Broken(FakeProvider):
    asked = 0
    error: Exception = LLMUnavailable("down")

    async def parse(self, **_: Any) -> Any:
        self.asked += 1
        raise self.error

    async def stream_round(self, **_: Any) -> AsyncGenerator[Any]:
        self.asked += 1
        raise self.error
        yield


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize("ask", [_ask, _chat])
async def test_a_paused_model_is_neither_called_nor_charged(engine: AsyncEngine, ask: Any) -> None:
    provider = Broken()
    gateway = LLMGateway(engine, get_settings(), provider)
    for _ in range(5):
        with pytest.raises(LLMUnavailable, match="down"):
            await ask(gateway)
    with pytest.raises(LLMPaused):
        await ask(gateway)
    assert provider.asked == 5
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT count(*), sum(cost_usd) FROM llm_calls"))).one()
    assert tuple(rows) == (5, 0)


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize("ask", [_ask, _chat])
@pytest.mark.parametrize("error", [LLMOutputInvalid("nonsense"), BudgetExceeded()])
async def test_other_errors_never_pause_a_model(
    engine: AsyncEngine, ask: Any, error: Exception
) -> None:
    provider = Broken()
    provider.error = error
    gateway = LLMGateway(engine, get_settings(), provider)
    for _ in range(7):
        with pytest.raises(type(error)):
            await ask(gateway)
    assert provider.asked == 7
