from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.embeddings.embedder import FakeEmbedder
from ranker.search.models import SearchResponse
from ranker.search.service import SearchRequest, search
from ranker.settings import get_settings
from tests.fixtures.search.jobs_seed import seed_bulk, seed_decoys

pytestmark = pytest.mark.usefixtures("clean_db")


async def run(engine: AsyncEngine, q: str) -> SearchResponse:
    return await search(engine, FakeEmbedder(), None, get_settings(), SearchRequest(q=q))


async def features(engine: AsyncEngine, log_id: UUID | None) -> dict[int, dict[str, Any]]:
    async with engine.connect() as conn:
        results = (
            await conn.execute(text("SELECT results FROM search_logs WHERE id = :i"), {"i": log_id})
        ).scalar_one()
    return {int(r["job_id"]): r["features"] for r in results}


async def lex_rank(engine: AsyncEngine, q: str, job_id: int) -> int | None:
    resp = await run(engine, q)
    return (await features(engine, resp.search_log_id))[job_id]["lex_rank"]


async def test_cpp_matches_skill_not_c_decoy(engine: AsyncEngine) -> None:
    ids = await seed_decoys(engine)
    assert await lex_rank(engine, "C++", ids["cpp"]) == 1
    assert await lex_rank(engine, "C++", ids["c"]) is None
    async with engine.connect() as conn:
        hits = {
            r[0]
            for r in await conn.execute(
                text("SELECT id FROM jobs WHERE skills_tsv @@ to_tsquery('simple', 'cplusplus')")
            )
        }
    assert hits == {ids["cpp"]}


async def test_cpp_developer_ranks_above_c_decoy(engine: AsyncEngine) -> None:
    ids = await seed_decoys(engine)
    order = [i.id for i in (await run(engine, "C++ developer")).items]
    assert order.index(ids["cpp"]) < order.index(ids["c"])


@pytest.mark.parametrize("q", ["golang", "Go developer", "golang developer"])
async def test_go_queries_hit_go_job(engine: AsyncEngine, q: str) -> None:
    ids = await seed_decoys(engine)
    assert await lex_rank(engine, q, ids["go"]) is not None
    if q == "golang":
        assert await lex_rank(engine, q, ids["cpp"]) is None


async def test_nodejs_query(engine: AsyncEngine) -> None:
    ids = await seed_decoys(engine)
    assert await lex_rank(engine, "node.js backend", ids["node"]) is not None


async def test_csharp_dotnet_query(engine: AsyncEngine) -> None:
    ids = await seed_decoys(engine)
    assert await lex_rank(engine, "C# .NET", ids["csharp"]) == 1
    assert await lex_rank(engine, "C# .NET", ids["c"]) is None


async def test_full_sentence_is_or_joined(engine: AsyncEngine) -> None:
    ids = await seed_decoys(engine)
    resp = await run(engine, "I want a senior backend role using python and kafka")
    async with engine.connect() as conn:
        lex_hits = (
            await conn.execute(
                text("SELECT lex_hits FROM search_logs WHERE id = :i"), {"i": resp.search_log_id}
            )
        ).scalar_one()
    assert lex_hits > 0
    assert (await features(engine, resp.search_log_id))[ids["senior"]]["lex_rank"] is not None


LEGACY_LEX_SQL = """WITH q AS (SELECT CASE WHEN numnode(plainto_tsquery('english',
CAST(:lex_text AS text))) = 0 THEN NULL ELSE replace(plainto_tsquery('english', CAST(:lex_text
AS text))::text, ' & ', ' | ')::tsquery END AS tq, CASE WHEN cardinality(CAST(:skill_tokens AS
text[])) = 0 THEN NULL ELSE to_tsquery('simple', array_to_string(CAST(:skill_tokens AS text[]),
' | ')) END AS sq), lex AS (   SELECT id, row_number() OVER (ORDER BY score DESC, id) AS r FROM
(     SELECT j.id,            coalesce(ts_rank_cd(j.tsv, q.tq), 0)              + CAST(:w_skill
AS float8) * coalesce(ts_rank_cd(j.skills_tsv, q.sq), 0) AS score     FROM jobs j, q     WHERE
j.status = 'active' AND j.canonical_job_id IS NULL       AND (j.tsv @@ q.tq OR j.skills_tsv @@
q.sq)            ORDER BY score DESC, j.id LIMIT :lex_k) s ) SELECT u.id, sum(1.0 /
(CAST(:rrf_k AS int) + u.r)) AS rrf,        min(u.r) FILTER (WHERE u.leg = 'lex') AS lex_rank,
min(u.r) FILTER (WHERE u.leg = 'vec') AS vec_rank,        min(u.dist) AS dist FROM (SELECT id,
r, 'lex' AS leg, CAST(NULL AS float8) AS dist FROM lex) u GROUP BY u.id ORDER BY rrf DESC, u.id
LIMIT :fused_k"""


async def test_lex_equivalence_and_gin(engine: AsyncEngine):
    from ranker.search.parse import parse_rules
    from ranker.search.sql import build_hybrid_sql, resolve_tsqueries, skill_tokens

    await seed_decoys(engine)
    await seed_bulk(engine, 1000, city_every=10)
    async with engine.begin() as conn:
        assert await resolve_tsqueries(conn, "the and", []) == (None, None)
        assert all(await resolve_tsqueries(conn, "c++ developer", ["cplusplus"]))
        stmt = build_hybrid_sql(legs="lex")
        for q in [
            "C++",
            "C++ developer",
            "golang",
            "Go developer",
            "golang developer",
            "node.js backend",
            "C# .NET",
            "I want a senior backend role using python and kafka",
            "Show me remote jobs in Pune",
            "Find me data roles with Spark",
            "I write Go for cloud services",
            "I am looking for C++ developers",
            "Can I work with Python and SQL?",
        ]:
            p = parse_rules(q)
            tokens = skill_tokens(p.skills)
            tq, sq = await resolve_tsqueries(conn, p.lex_text, tokens)
            params = dict(
                lex_text=p.lex_text,
                skill_tokens=tokens,
                tq=tq,
                sq=sq,
                w_skill=0.5,
                lex_k=100,
                rrf_k=60,
                fused_k=100,
            )
            assert (await conn.execute(stmt, params)).all() == (
                await conn.execute(text(LEGACY_LEX_SQL), params)
            ).all()
        await conn.execute(text("ANALYZE jobs"))
        await conn.execute(text("SET LOCAL enable_indexscan=off"))
        await conn.execute(text("SET LOCAL enable_seqscan=off"))
        plan = str(
            (
                await conn.execute(
                    text("EXPLAIN (FORMAT JSON) " + stmt.text),
                    dict(
                        tq="zebrafish",
                        sq="cplusplus",
                        w_skill=0.5,
                        lex_k=100,
                        rrf_k=60,
                        fused_k=100,
                    ),
                )
            ).scalar_one()
        )
        assert (
            "Bitmap Index Scan" in plan and "jobs_tsv_gin" in plan and "jobs_skills_tsv_gin" in plan
        )


async def test_empty_lex_no_embedding(engine: AsyncEngine):
    await seed_decoys(engine)
    response = await search(engine, None, None, get_settings(), SearchRequest(q="the and"))
    assert not response.items and response.degraded
