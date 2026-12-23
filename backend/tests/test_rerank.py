import asyncio
import json
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.llm.client import LLMGateway
from ranker.llm.errors import BudgetExceeded, LLMUnavailable
from ranker.llm.providers import MessageParam, ParsedResult
from ranker.llm.providers.fake import FakeProvider
from ranker.llm.rerank_schema import JobScore, ScoreBatch
from ranker.search.config import RerankConfig
from ranker.services.rerank import RerankResult, rerank
from ranker.settings import get_settings

pytestmark = pytest.mark.usefixtures("clean_db")


class Cache:
    def __init__(self) -> None:
        self.entries: dict[tuple[UUID, str], int] = {}

    async def get_many(self, owner: UUID, keys: dict[int, str]) -> dict[int, int]:
        return {i: self.entries[owner, k] for i, k in keys.items() if (owner, k) in self.entries}

    async def put_many(self, owner: UUID, keys: dict[int, str], scores: dict[int, int]) -> None:
        self.entries.update({(owner, keys[i]): score for i, score in scores.items()})


def respond(messages: list[MessageParam]) -> ScoreBatch:
    payload = json.loads(str(messages[0]["content"]))
    return ScoreBatch(scores=[JobScore(job_id=j["job_id"], relevance=2) for j in payload["jobs"]])


async def guest(engine: AsyncEngine) -> UUID:
    async with engine.begin() as conn:
        return (
            await conn.execute(text("INSERT INTO users DEFAULT VALUES RETURNING id"))
        ).scalar_one()


class Scenario:
    def __init__(self, engine: AsyncEngine, owner: UUID) -> None:
        self.provider = FakeProvider({"ScoreBatch": respond})
        self.gateway = LLMGateway(engine, get_settings(), self.provider)
        self.cache = Cache()
        self.owner = owner
        self.jobs: dict[int, dict[str, object]] = {i: {"title": "Python"} for i in range(1, 22)}
        self.filters: dict[str, object] = {"cities": ["Delhi", "Pune"]}
        self.config = RerankConfig(enabled=True)

    async def run(self) -> RerankResult:
        return await rerank(
            gateway=self.gateway,
            cache=self.cache,
            config=self.config,
            owner=self.owner,
            profile_hash="v1",
            profile={"skills": ["Python"]},
            query="Python",
            filters=self.filters,
            jobs=self.jobs,
        )


async def test_cold_warm_and_isolation(engine: AsyncEngine) -> None:
    s = Scenario(engine, await guest(engine))
    cold = await s.run()
    assert cold.scores == dict.fromkeys(range(1, 21), 2)
    s.filters["cities"] = ["Pune", "Delhi"]
    assert await s.run() == cold
    assert len(s.provider.calls) == 1
    s.jobs[3]["title"] = "Backend"
    assert await s.run() == cold
    assert len(s.provider.calls) == 2
    assert len(json.loads(s.provider.calls[-1]["messages"][0]["content"])["jobs"]) == 1
    s.owner = await guest(engine)
    assert await s.run() == cold
    assert len(s.provider.calls) == 3
    assert "Python" not in str(s.cache.entries)


@pytest.mark.parametrize("amount,denied", [("3.95", False), ("4", True), ("5", True)])
async def test_budget(engine: AsyncEngine, amount: str, denied: bool) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO llm_monthly_spend VALUES "
                "(date_trunc('month',now() AT TIME ZONE 'UTC')::date,:amount)"
            ),
            {"amount": Decimal(amount)},
        )
    s = Scenario(engine, await guest(engine))
    result = await s.run()
    assert result.degraded is denied
    assert len(s.provider.calls) == int(not denied)
    if amount == "5":
        with pytest.raises(BudgetExceeded):
            await s.gateway.structured(
                purpose="chat",
                tier="agent",
                schema=ScoreBatch,
                system="",
                messages=[],
                max_tokens=1,
                est_input_tokens=1,
                private=True,
            )
        assert not s.provider.calls


async def test_concurrent_pending(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO llm_calls (purpose,model,cost_usd,success) "
                "VALUES ('chat','m',3.9999,true)"
            )
        )
    entered = asyncio.Event()
    release = asyncio.Event()

    class WaitingProvider(FakeProvider):
        async def parse[T: BaseModel](
            self,
            *,
            model: str,
            schema: type[T],
            system: str,
            messages: list[MessageParam],
            max_tokens: int,
            private: bool = False,
        ) -> ParsedResult[T]:
            entered.set()
            await release.wait()
            return await super().parse(
                model=model,
                schema=schema,
                system=system,
                messages=messages,
                max_tokens=max_tokens,
                private=private,
            )

    s = Scenario(engine, await guest(engine))
    provider = WaitingProvider({"ScoreBatch": respond})
    s.gateway = LLMGateway(engine, get_settings(), provider)
    first = asyncio.create_task(s.run())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert (await s.run()).reason == "budget"
    finally:
        release.set()
    assert not (await first).degraded
    assert len(provider.calls) == 1


async def test_failures(engine: AsyncEngine) -> None:
    s = Scenario(engine, await guest(engine))
    s.config = RerankConfig()
    assert not (await s.run()).scores
    assert not s.provider.calls
    s.config = RerankConfig(enabled=True)
    s.provider.responses["ScoreBatch"] = lambda _: ScoreBatch(
        scores=[JobScore(job_id=1, relevance=2)]
    )
    assert (await s.run()).reason == "invalid"
    s.provider.responses["ScoreBatch"] = LLMUnavailable()
    assert (await s.run()).degraded
    assert not s.cache.entries
    assert not s.gateway.available("jev")


async def test_deadline(engine: AsyncEngine) -> None:
    class Slow(Cache):
        async def get_many(self, owner: UUID, keys: dict[int, str]) -> dict[int, int]:
            await asyncio.sleep(1)
            return {}

    s = Scenario(engine, await guest(engine))
    s.cache = Slow()
    s.config = RerankConfig(enabled=True, timeout_s=0.01)
    assert (await s.run()).reason == "timeout"
    assert not s.provider.calls
