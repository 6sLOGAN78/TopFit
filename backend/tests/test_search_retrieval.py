"""Differential tests use the original SQL as an independent oracle."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.embeddings.embedder import FakeEmbedder
from ranker.search import retrieval
from ranker.search.models import SearchFilters
from ranker.search.service import SearchOptions, SearchRequest, search
from ranker.settings import get_settings
from tests.fixtures.search.jobs_seed import add_job, seed_bulk, seed_decoys

pytestmark = pytest.mark.usefixtures("clean_db")


async def _compare(engine: AsyncEngine, q: str, filters: SearchFilters | None = None) -> list[int]:
    now = datetime.now(UTC)
    results = []
    for enabled in (False, True):
        settings = get_settings().model_copy(update={"search_projection": enabled})
        result = await search(
            engine,
            FakeEmbedder(),
            None,
            settings,
            SearchRequest(q=q, filters=filters),
            options=SearchOptions(now=now),
        )
        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT ranked_ids, results,set_aside FROM search_logs WHERE id=:id"),
                    {"id": result.search_log_id},
                )
            ).one()
        results.append((row.ranked_ids, row.results, row.set_aside, result.relax))
        if result.next_cursor:
            page = await search(
                engine,
                FakeEmbedder(),
                None,
                settings,
                SearchRequest(q=q, cursor=result.next_cursor),
            )
            assert [item.id for item in page.items] == row.ranked_ids[20:40]
    assert results[0] == results[1]
    return results[0][0]


async def test_exact_parity(engine: AsyncEngine):
    await seed_decoys(engine)
    await seed_bulk(engine, 250, city_every=2)
    await add_job(engine, title="Engineer", employment_type="unknown", posted_days_ago=40)
    await add_job(engine, title="Engineer", remote_type="remote", remote_eligibility="us_only")
    for _ in range(2):
        await add_job(engine, title="Backend", company="Tie", embed_text="backend")
    await retrieval.warm(engine)
    assert retrieval.current(engine) is not None
    for q in (
        "python backend",
        "C++ developer",
        "C# .NET",
        "Go developer",
        "node.js",
        "the and",
        "senior backend engineer",
        "python today",
        "remote docker",
    ):
        await _compare(engine, q)
    assert len(await _compare(engine, "backend", SearchFilters(cities=["Pune"]))) == 100
    await _compare(
        engine,
        "backend",
        SearchFilters(
            employment_types=["contract"],
            min_salary_lpa=10,
            posted_within_days=7,
            exclude_estimates=True,
        ),
    )


async def test_refresh_and_fallback(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch):
    await seed_bulk(engine, 25)
    await retrieval.warm(engine)
    old = retrieval.current(engine)
    jid = await add_job(engine, title="Cobalt Engineer", city="Pune")
    assert jid in await _compare(engine, "cobalt")
    await asyncio.gather(retrieval.warm(engine), retrieval.warm(engine))
    assert retrieval.current(engine) is not old
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET city='Boston',cities='{Boston}' WHERE id=:j"), {"j": jid}
        )
    assert jid not in await _compare(engine, "cobalt Pune")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET status='expired' WHERE id=:j"), {"j": jid})

    async def fail(*args: object):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(retrieval, "load_postings", fail)
    await retrieval.warm(engine)
    assert jid not in await _compare(engine, "cobalt")


async def test_workers_recheck_generation(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch):
    from sqlalchemy.ext.asyncio import create_async_engine

    peer = create_async_engine(engine.url)
    try:
        await seed_bulk(engine, 35)
        await asyncio.gather(retrieval.warm(engine), retrieval.warm(peer))
        async with peer.begin() as conn:
            assert await retrieval.checked(conn) is not None
            jid = await add_job(engine, title="Zircon engineer")
            # This search still sees the old snapshot through hydration.
            assert not (
                await conn.execute(text("SELECT 1 FROM jobs WHERE id=:id"), {"id": jid})
            ).first()
        async with peer.begin() as conn:
            assert await retrieval.checked(conn) is None
        assert jid in await _compare(peer, "zircon")
        await retrieval.warm(peer)
        async with engine.begin() as conn:
            assert await retrieval.checked(conn) is None
        async with peer.begin() as conn:
            assert await retrieval.checked(conn) is not None
        # A failed revision query must not abort the surrounding transaction.
        monkeypatch.setattr(retrieval, "_REV", text("SELECT 1/0"))
        assert jid in await _compare(peer, "zircon")
    finally:
        await peer.dispose()


async def _found(engine: AsyncEngine, q: str, filters: SearchFilters | None = None) -> set[int]:
    settings = get_settings().model_copy(update={"search_index_max_stale_s": 300})
    page = await search(engine, FakeEmbedder(), None, settings, SearchRequest(q=q, filters=filters))
    return {item.id for item in page.items}


async def test_old_index_serves_while_jobs_change(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
):
    closing, moving, staying = [
        await add_job(engine, title="Cobalt Engineer", city="Pune", company=f"C{i}")
        for i in range(3)
    ]
    await retrieval.warm(engine)
    added = await add_job(engine, title="Cobalt Engineer", city="Pune", company="New")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET status='expired' WHERE id=:j"), {"j": closing})
        await conn.execute(
            text("UPDATE jobs SET city='Delhi',cities='{Delhi}' WHERE id=:j"), {"j": moving}
        )
    async with engine.begin() as conn:
        assert await retrieval.checked(conn) is None
        assert await retrieval.checked(conn, 300) is retrieval.current(engine)
    pune = SearchFilters(cities=["Pune"])
    # The closed job and the one that moved away are gone at once. The new one has to wait.
    assert await _found(engine, "cobalt", pune) == {staying}
    await retrieval.warm(engine)
    assert await _found(engine, "cobalt", pune) == {staying, added}


async def test_old_index_is_dropped_when_it_cannot_be_renewed(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
):
    clock = 1000.0
    monkeypatch.setattr(retrieval, "time", SimpleNamespace(monotonic=lambda: clock))
    await add_job(engine, title="Cobalt Engineer")
    await retrieval.warm(engine)
    clock += 5000
    await retrieval.warm(engine)  # nothing changed, so the old index is confirmed again
    added = await add_job(engine, title="Cobalt Engineer", company="New")

    async def fail(*args: object):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(retrieval, "load_postings", fail)
    clock += 299
    await retrieval.warm(engine)
    assert added not in await _found(engine, "cobalt")
    clock += 1
    assert added in await _found(engine, "cobalt")


def test_exact_salary_floor_prunes_like_sql():
    """Profile salary floors are exact INR; the in-memory prune must not round them to lakhs."""
    import uuid

    import numpy as np

    from ranker.search.retrieval import Projection

    n = 3
    proj = Projection(
        revision=uuid.uuid4(),
        ids=np.array([1, 2, 3], dtype=np.int64),
        vectors=np.zeros((n, 384), dtype=np.float32),
        norms=np.ones(n),
        postings=None,  # pyright: ignore[reportArgumentType]
        groups={},
        geo=np.ones(n, dtype=np.bool_),
        remote=np.zeros(n, dtype=np.bool_),
        salary=np.array([1_000_000.0, 1_040_000.0, 1_060_000.0]),
        estimated=np.zeros(n, dtype=np.bool_),
        posted=np.zeros(n),
    )
    f = SearchFilters(min_salary_lpa=10)
    assert proj.eligible(f, None).tolist() == [True, True, True]
    assert proj.eligible(f, None, min_salary_inr=1_050_000).tolist() == [False, False, True]
