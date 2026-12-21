from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.llm.client import LLMGateway
from ranker.llm.providers.fake import FakeProvider
from ranker.llm.rerank_schema import ScoreBatch
from ranker.settings import get_settings
from ranker.spike.rerank_bench import plan, run


@pytest.mark.parametrize("value", [True, -1, 4, 1.0, "2"])
def test_strict_relevance(value: object) -> None:
    with pytest.raises(ValidationError):
        ScoreBatch.model_validate({"scores": [{"job_id": 1, "relevance": value}]})


def test_exact_ids_only() -> None:
    def batch(ids: list[int]) -> ScoreBatch:
        return ScoreBatch.model_validate({"scores": [{"job_id": i, "relevance": 0} for i in ids]})

    assert batch([2, 1]).checked([1, 2]) == {1: 0, 2: 0}
    for ids in ([1], [1, 1], [1, 2, 3], [2, 3]):
        with pytest.raises(ValueError):
            batch(ids).checked([1, 2])
    with pytest.raises(ValidationError):
        batch([1]).model_validate({"scores": [{"job_id": 1, "relevance": 0, "reason": "invented"}]})


def test_live_limits() -> None:
    assert plan(5)["calls"] == 16
    for calls, usd in [(0, 1), (15, 1), (16, 0)]:
        with pytest.raises(ValueError):
            plan(5, live=True, max_calls=calls, max_usd=Decimal(usd))


@pytest.mark.usefixtures("clean_db")
async def test_invalid_batch_rejected(engine: AsyncEngine) -> None:
    fake = FakeProvider(
        {
            "ScoreBatch": lambda _: ScoreBatch.model_validate(
                {"scores": [{"job_id": 1, "relevance": 2}]}
            )
        }
    )
    report = await run(engine, LLMGateway(engine, get_settings(), fake), 1)
    assert len(fake.calls) == 4
    assert all(row["error"] == "ValueError" for row in report)
