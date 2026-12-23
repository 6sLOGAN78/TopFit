"""MMR before the company cap, on the guest and the personal path (RANK-10)."""

import math
import random
import time
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.embeddings.embedder import FakeEmbedder
from ranker.search import service
from ranker.search.config import Diversity, ranking_config
from ranker.search.rank import (
    Candidate,
    ProfileCandidate,
    RankUser,
    Scored,
    apply_company_cap,
    diversify,
    mmr,
    rank,
)
from ranker.search.service import SearchOptions, SearchRequest, search
from ranker.services import recommendations
from ranker.services.rerank import RerankResult
from ranker.settings import get_settings
from tests.fixtures.search.jobs_seed import add_job
from tests.test_feedback import guest
from tests.test_feedback_vector import Feed, act, axis, recompute
from tests.test_memory_effects import add

NOW = datetime(2026, 11, 22, tzinfo=UTC)
CFG = ranking_config()
ON = Diversity(mmr_lambda=0.8)
OFF = Diversity(mmr_lambda=1.0)


def scored(jid: int, score: float, company: str | None = None) -> Scored:
    c = Candidate(jid, 0.01, 1, None, None, company or f"c{jid}", NOW, True, False, False, False)
    return Scored(c, score, {})


def ids(items: Sequence[Any]) -> list[int]:
    return [i.candidate.id for i in items]


pools = st.lists(
    st.tuples(
        st.floats(0, 1),
        st.sampled_from("abcd"),
        st.one_of(st.none(), st.lists(st.floats(-1, 1), min_size=3, max_size=3)),
    ),
    max_size=30,
).map(
    lambda rows: (
        sorted(
            (scored(i, s, c) for i, (s, c, _) in enumerate(rows)),
            key=lambda x: (-x.score, x.candidate.id),
        ),
        {i: v for i, (_, _, v) in enumerate(rows) if v is not None},
    )
)


@given(pools)
def test_lambda_one_is_the_company_cap_alone(pool: Any) -> None:
    items, vectors = pool
    assert mmr(items, vectors, 1.0, 50) == items
    assert diversify(items, vectors, OFF) == apply_company_cap(items, 2)


@given(pools, st.integers(1, 40), st.floats(0.05, 1))
def test_nothing_is_lost_and_the_first_and_the_tail_stay(
    pool: Any, window: int, lam: float
) -> None:
    items, vectors = pool
    out = mmr(items, vectors, lam, window)
    assert Counter(ids(out)) == Counter(ids(items))
    assert out[:1] == items[:1]
    assert out[window:] == items[window:]


def test_near_duplicates_are_spread_out() -> None:
    same = {i: [1.0, 0.01 * i, 0.0] for i in (1, 2, 3)}
    # The last job sets the bottom of the scale, as the tail of a real window does.
    items = [scored(1, 0.90), scored(2, 0.89), scored(3, 0.88), scored(4, 0.87), scored(5, 0.1)]
    out = mmr(items, {**same, 4: [0.0, 0.0, 1.0], 5: [0.0, 1.0, 0.0]}, 0.8, 50)
    assert ids(out)[:2] == [1, 4]
    assert [s.score for s in out][:2] == [0.90, 0.87]  # the stored score is untouched


def test_the_cap_still_holds_after_mmr() -> None:
    rng = random.Random(1)  # noqa: S311 - test data
    items = [scored(i, 1 - i / 100, "abcdefg"[i % 7]) for i in range(40)]
    vectors = {i: [rng.gauss(0, 1) for _ in range(8)] for i in range(40)}
    out = diversify(items, vectors, ON)
    assert max(Counter(s.candidate.company_key for s in out[:10]).values()) <= 2
    assert sorted(ids(out)) == list(range(40))


def test_missing_and_zero_vectors_count_as_unlike_everything() -> None:
    items = [scored(1, 1.0), scored(2, 0.9), scored(3, 0.89), scored(4, 0.0)]
    assert ids(mmr(items, {}, 0.8, 50)) == [1, 2, 3, 4]
    out = mmr(items, {1: [1.0, 0.0], 2: [1.0, 0.0], 3: [0.0, 0.0]}, 0.8, 50)
    assert ids(out) == [1, 3, 2, 4]


def test_equal_scores_keep_a_stable_order() -> None:
    items = [scored(i, 0.5) for i in range(1, 8)]
    assert ids(mmr(items, {}, 0.8, 50)) == list(range(1, 8))
    same = {i: [0.3, 0.7, 0.1] for i in range(1, 8)}
    assert ids(mmr(items, same, 0.8, 50)) == list(range(1, 8))


@pytest.mark.parametrize("bad", [0, -0.1, 1.01, math.nan])
def test_lambda_is_bounded(bad: float) -> None:
    with pytest.raises(ValidationError):
        Diversity(mmr_lambda=bad)


def test_fifty_items_take_under_five_milliseconds() -> None:
    rng = random.Random(2)  # noqa: S311 - test data
    items = [scored(i, 1 - i / 100) for i in range(50)]
    vectors = {i: [rng.gauss(0, 1) for _ in range(384)] for i in range(50)}
    times: list[float] = []
    for _ in range(20):
        start = time.perf_counter()
        mmr(items, vectors, 0.8, 50)
        times.append(time.perf_counter() - start)
    assert min(times) < 0.005  # the best run, so a busy machine does not fail the test


def test_rank_spreads_the_personal_shortlist() -> None:
    vectors = [axis(0), axis(0), axis(0), axis(0, 5), axis(9)]
    pool = [
        ProfileCandidate(i, f"c{i}", NOW, embedding=v, skills=["python"], lex_rank=i)
        for i, v in enumerate(vectors, 1)
    ]
    user = RankUser(NOW, query_vector=axis(0, 5), skills=["python"])

    def order(lam: float, **kw: bool) -> list[int]:
        cfg = CFG.model_copy(update={"diversity": Diversity(mmr_lambda=lam)})
        return ids(rank(pool, user, cfg, **kw))

    plain = order(1.0)
    assert plain == order(0.8, diversify=False)
    # Job 4 leads, then the three copies. The unlike job 5 no longer waits for all of them.
    assert plain == [4, 1, 2, 3, 5]
    cfg = CFG.model_copy(update={"diversity": ON})
    assert ids(rank(pool, user, cfg)) == ids(
        diversify(rank(pool, user, cfg, diversify=False), {c.id: c.embedding for c in pool}, ON)
    )


# --- through the service -------------------------------------------------------------------


async def seed_similar(engine: AsyncEngine) -> dict[int, str]:
    """Three copies of one posting at different companies, and unlike postings."""
    texts = ["copy", "copy", "copy", "robots", "gardens", "ledgers"]
    out: dict[int, str] = {}
    for n, words in enumerate(texts):
        jid = await add_job(
            engine,
            title="Python Developer",
            company=f"Company {n}",
            skills=["python"],
            description="python developer",
            embed_text=words,
        )
        out[jid] = words
    return out


async def guest_search(engine: AsyncEngine, **options: Any) -> list[int]:
    response = await search(
        engine,
        FakeEmbedder(),
        None,
        get_settings(),
        SearchRequest(q="python developer"),
        options=SearchOptions(**options),
    )
    return [item.id for item in response.items]


@pytest.mark.usefixtures("clean_db")
async def test_guest_search_uses_mmr_and_logs_the_final_order(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    kinds = await seed_similar(engine)
    seen: list[tuple[list[Scored], dict[int, Sequence[float]]]] = []

    def spy(items: Any, vectors: Any, cfg: Any) -> Any:
        seen.append((items, vectors))
        return diversify(items, vectors, cfg)

    monkeypatch.setattr(service, "diversify", spy)
    monkeypatch.setattr(ranking_config().diversity, "mmr_lambda", 1.0)
    before = await guest_search(engine)
    assert seen[0][1] == {}  # no vectors are fetched while MMR is off
    assert before == ids(apply_company_cap(seen[0][0], 2))

    monkeypatch.setattr(ranking_config().diversity, "mmr_lambda", 0.8)
    after = await guest_search(engine)
    items, vectors = seen[1]
    assert ids(items) == ids(seen[0][0])
    assert set(vectors) == set(kinds) and all(len(v) == 384 for v in vectors.values())
    assert sorted(after) == sorted(before)
    assert after == ids(diversify(items, vectors, ranking_config().diversity))
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT ranked_ids,results FROM search_logs ORDER BY created_at DESC LIMIT 1")
            )
        ).one()
    assert list(row.ranked_ids) == after == [r["job_id"] for r in row.results]
    score = {s.candidate.id: s.score for s in items}
    assert [r["score"] for r in row.results] == [score[i] for i in after]


@pytest.mark.usefixtures("clean_db")
async def test_eval_variants_without_signals_skip_mmr(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await seed_similar(engine)
    monkeypatch.setattr(service, "diversify", lambda *_: pytest.fail("must not run"))
    monkeypatch.setattr(ranking_config().diversity, "mmr_lambda", 0.8)
    assert await guest_search(engine, apply_signals=False, log=False)


@pytest.fixture
def feed(client: Any, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> Feed:
    return Feed(client, engine, monkeypatch)


@pytest.mark.usefixtures("clean_db")
async def test_the_model_scores_the_top_twenty_before_mmr(
    feed: Feed, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await feed.start()
    for n in range(30):
        await feed.job(like=1 + n // 3 % 3, company=f"Company {n}", posted_days_ago=n)
    sent: list[list[int]] = []
    scores: dict[int, int] = {}

    async def fake(**kwargs: Any) -> RerankResult:
        sent.append(list(kwargs["jobs"]))
        return RerankResult(scores, False, None)

    monkeypatch.setattr(recommendations, "rerank", fake)
    monkeypatch.setattr(ranking_config().rerank, "enabled", True)
    orders: list[list[int]] = []
    for lam in (1.0, 0.8):
        monkeypatch.setattr(ranking_config().diversity, "mmr_lambda", lam)
        orders.append(feed.order())
    assert sent[0] == sent[1] and len(sent[0]) == 20
    assert orders[0] != orders[1]  # MMR applies when the model returned nothing
    scores.update({i: 3 for i in sent[0][:5]})
    orders.append(feed.order())
    assert orders[2] != orders[1] and set(orders[2][:2]) <= set(sent[0][:5])


@pytest.mark.usefixtures("clean_db")
async def test_the_vector_can_be_switched_off_without_the_avoid_sets(
    feed: Feed, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await feed.start()
    liked = await feed.job(like=1, seniority="mid")
    alike = await feed.job(like=1, seniority="mid", company="Alike")
    senior = await feed.job(like=2, seniority="senior")
    other = await feed.job(like=3, seniority="senior", company="Other")
    await act(engine, owner, liked, "save")
    await act(engine, owner, other, "skip", "too_senior")
    assert await recompute(engine, owner, feed.model)
    feed.order()
    assert feed.features == {alike: 1.0, senior: 0.0}

    monkeypatch.setattr(ranking_config(), "use_feedback_vector", False)
    feed.order()
    assert feed.features == {alike: 0.5, senior: 0.0}


@pytest.mark.usefixtures("clean_db")
async def test_moving_avoided_jobs_last_keeps_the_company_limit(
    client: Any, engine: AsyncEngine
) -> None:
    """Without a profile, avoided jobs leave the top 10 and open places in it. A third job of
    one company must not take one of them while other companies are waiting."""
    company: dict[int, str] = {}

    async def jobs(name: str, count: int, days: float) -> None:
        for _ in range(count):
            jid = await add_job(
                engine,
                title="Python Developer",
                company=name,
                skills=["python"],
                description="python developer",
                posted_days_ago=days,
            )
            company[jid] = name

    await jobs("Busy", 4, 0)
    await jobs("Globex", 2, 1)
    for n in range(12):
        await jobs(f"Company {n}", 1, 10 + n)
    owner, _ = guest(client)
    response = await search(
        engine,
        FakeEmbedder(),
        None,
        get_settings(),
        SearchRequest(q="python developer", user_id=owner),
    )
    before = [company[item.id] for item in response.items]
    assert before[:10].count("Busy") == before[:10].count("Globex") == 2

    await add(engine, owner, ("disliked_companies", "Globex"))
    response = await search(
        engine,
        FakeEmbedder(),
        None,
        get_settings(),
        SearchRequest(q="python developer", user_id=owner),
    )
    after = [company[item.id] for item in response.items]
    assert after[-2:] == ["Globex", "Globex"]
    assert after[:10].count("Busy") == 2
    assert sorted(after) == sorted(before)
