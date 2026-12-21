import json
from typing import Literal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.embeddings.embedder import FakeEmbedder
from ranker.embeddings.service import vector_literal
from ranker.search.sql import apply_vector_mode, build_hybrid_sql
from tests.fixtures.search.jobs_seed import seed_bulk

pytestmark = pytest.mark.usefixtures("clean_db")

PUNE = "AND j.city = 'Pune'"


def _params() -> dict[str, object]:
    return {
        "qvec": vector_literal(FakeEmbedder().embed(["backend engineer"])[0]),
        "vec_k": 100,
        "rrf_k": 60,
        "fused_k": 1000,
    }


async def _run(
    engine: AsyncEngine, mode: Literal["exact", "hnsw"], filter_sql: str
) -> tuple[int, str]:
    stmt = build_hybrid_sql(filter_sql, legs="vec", vector_mode=mode)
    async with engine.begin() as conn:
        await apply_vector_mode(conn, mode)
        if mode == "hnsw":
            await conn.execute(text("SET LOCAL enable_sort=off"))
            await conn.execute(text("SELECT set_config('enable_seqscan', 'off', true)"))
            # keep the planner off btree/bitmap paths so the plan check is not cost-flaky
            await conn.execute(text("SELECT set_config('enable_bitmapscan', 'off', true)"))
        rows = (await conn.execute(stmt, _params())).all()
        plan = (
            await conn.execute(text("EXPLAIN (FORMAT JSON) " + stmt.text), _params())
        ).scalar_one()
    return len(rows), json.dumps(plan)


@pytest.mark.parametrize("filter_sql", ["", PUNE])
async def test_exact_returns_full_k_without_index_or_cte(
    engine: AsyncEngine, filter_sql: str
) -> None:
    await seed_bulk(engine, 1000, city_every=10)
    async with engine.begin() as conn:
        await conn.execute(text("ANALYZE jobs"))
    n, plan = await _run(engine, "exact", filter_sql)
    assert n == 100
    assert "CTE Scan" not in plan
    assert "jobs_embedding_hnsw" not in plan


@pytest.mark.parametrize("filter_sql", ["", PUNE])
async def test_hnsw_mode_returns_full_k(engine: AsyncEngine, filter_sql: str) -> None:
    await seed_bulk(engine, 1000, city_every=10)
    async with engine.begin() as conn:
        await conn.execute(text("ANALYZE jobs"))
    n, plan = await _run(engine, "hnsw", filter_sql)
    assert n == 100
    assert "CTE Scan" not in plan
    if not filter_sql:
        assert "jobs_embedding_hnsw" in plan


async def test_default_ef_search_would_truncate(engine: AsyncEngine) -> None:
    """Documents why hnsw mode sets ef_search: the default 40 caps an index scan."""
    await seed_bulk(engine, 1000, city_every=10)
    async with engine.begin() as conn:
        await conn.execute(text("ANALYZE jobs"))
    stmt = build_hybrid_sql("", legs="vec", vector_mode="hnsw")
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('enable_seqscan', 'off', true)"))
        n = len((await conn.execute(stmt, _params())).all())
    assert n <= 100


@pytest.mark.parametrize("filter_sql", ["", PUNE])
async def test_hybrid_and_setaside_use_hnsw(engine: AsyncEngine, filter_sql: str):
    from ranker.search.sql import build_set_aside_sql

    await seed_bulk(engine, 1000, city_every=10)
    async with engine.begin() as conn:
        await conn.execute(text("ANALYZE jobs"))
    assert "ORDER BY dist, j.id LIMIT :vec_k" in build_hybrid_sql().text
    async with engine.begin() as conn:
        await apply_vector_mode(conn, "hnsw")
        await conn.execute(text("SET LOCAL enable_seqscan=off"))
        await conn.execute(text("SET LOCAL enable_sort=off"))
        for stmt in (
            build_hybrid_sql(filter_sql, vector_mode="hnsw"),
            build_set_aside_sql({}, vector_mode="hnsw"),
        ):
            assert "ORDER BY dist LIMIT :vec_k" in stmt.text and "ORDER BY dist, id" in stmt.text
            params = dict(_params(), tq="developer", sq="python", lex_k=100, w_skill=0.5)
            plan = str(
                (
                    await conn.execute(text("EXPLAIN (FORMAT JSON) " + stmt.text), params)
                ).scalar_one()
            )
            assert "jobs_embedding_hnsw" in plan and "Index Scan" in plan
