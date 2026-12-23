"""Paging is a walk over one stored ranking (SRCH-08, 06-RESEARCH section 6)."""

import asyncio
from collections import Counter
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
import time_machine
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from ranker.embeddings.embedder import FakeEmbedder
from ranker.llm.client import LLMGateway
from ranker.llm.providers import MessageParam
from ranker.llm.providers.fake import FakeProvider
from ranker.llm.rerank_schema import JobScore, ScoreBatch
from ranker.search.config import GuestWeights, ProfileWeights, ranking_config
from ranker.search.models import SearchResponse
from ranker.search.service import SearchRequest, search
from ranker.settings import get_settings
from tests.fixtures.search.jobs_seed import add_job, seed_bulk
from tests.test_feedback_vector import act, recompute, run, scalar
from tests.test_memory_effects import approve, put

Q = "python backend"


async def _seed45(engine: AsyncEngine) -> None:
    for i in range(45):
        await add_job(
            engine,
            title=f"Backend Engineer {i}",
            skills=["Python"],
            description="python backend services",
            company=f"Co{i}",
            city="Bengaluru",
            country_code="IN",
            posted_days_ago=i / 10,
        )


async def _count_logs(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        return int((await conn.execute(text("SELECT count(*) FROM search_logs"))).scalar_one())


@pytest.mark.usefixtures("clean_db")
async def test_paging_walks_ranked_ids(engine: AsyncEngine) -> None:
    await _seed45(engine)
    s = get_settings()
    p1 = await search(engine, FakeEmbedder(), None, s, SearchRequest(q=Q))
    assert len(p1.items) == 20
    assert p1.next_cursor
    async with engine.connect() as conn:
        ranked = (await conn.execute(text("SELECT ranked_ids FROM search_logs"))).scalar_one()
    assert [i.id for i in p1.items] == ranked[:20]
    p2 = await search(engine, FakeEmbedder(), None, s, SearchRequest(q=Q, cursor=p1.next_cursor))
    assert [i.id for i in p2.items] == ranked[20:40]
    assert p2.next_cursor
    assert p2.items[0].why_matched
    p3 = await search(engine, FakeEmbedder(), None, s, SearchRequest(q=Q, cursor=p2.next_cursor))
    assert [i.id for i in p3.items] == ranked[40:45]
    assert p3.next_cursor is None
    assert await _count_logs(engine) == 1


@pytest.mark.usefixtures("clean_db")
async def test_expired_job_skipped_without_duplicates(engine: AsyncEngine) -> None:
    await _seed45(engine)
    s = get_settings()
    p1 = await search(engine, FakeEmbedder(), None, s, SearchRequest(q=Q))
    assert p1.next_cursor
    async with engine.connect() as conn:
        ranked = (await conn.execute(text("SELECT ranked_ids FROM search_logs"))).scalar_one()
    victim = ranked[25]
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET status = 'expired' WHERE id = :i"), {"i": victim})
    p2 = await search(engine, FakeEmbedder(), None, s, SearchRequest(q=Q, cursor=p1.next_cursor))
    ids = [i.id for i in p2.items]
    assert victim not in ids
    assert len(ids) == 19
    assert len(set(ids)) == len(ids)
    assert not set(ids) & {i.id for i in p1.items}


@pytest.fixture
def seeded45(database_url: str) -> None:
    eng = create_engine(database_url)
    with eng.begin() as conn:
        conn.execute(text("TRUNCATE jobs, companies, search_logs RESTART IDENTITY CASCADE"))
    eng.dispose()

    async def _seed() -> None:
        a_eng = create_async_engine(database_url)
        try:
            await _seed45(a_eng)
        finally:
            await a_eng.dispose()

    asyncio.run(_seed())


def test_tampered_cursor_is_422_envelope(client: TestClient, seeded45: None) -> None:
    ok = client.get("/api/jobs/search", params={"q": Q}).json()
    cursor = ok["next_cursor"]
    assert cursor
    for bad in (cursor + "x", "garbage", cursor[:-3]):
        r = client.get("/api/jobs/search", params={"q": Q, "cursor": bad})
        assert r.status_code == 422
        body = r.json()
        assert body["error"]["message"] == "invalid_cursor"
    good = client.get("/api/jobs/search", params={"q": Q, "cursor": cursor})
    assert good.status_code == 200
    assert len(good.json()["items"]) == 20


# --- nothing done between two pages reorders or repeats the list ----------------------------


class Pager:
    """One reader of one list: a guest, or an owner with a profile on search or the feed."""

    def __init__(
        self,
        engine: AsyncEngine,
        owner: UUID | None = None,
        feed: bool = False,
        gateway: LLMGateway | None = None,
    ) -> None:
        self.engine, self.owner, self.feed, self.gateway = engine, owner, feed, gateway

    async def get(self, cursor: str | None = None) -> SearchResponse:
        return await search(
            self.engine,
            FakeEmbedder(),
            self.gateway,
            get_settings(),
            SearchRequest(
                q="" if self.feed else Q, user_id=self.owner, feed=self.feed, cursor=cursor
            ),
        )

    async def rest(self, cursor: str | None) -> list[list[int]]:
        """Every page from ``cursor`` to the end."""
        pages: list[list[int]] = []
        while cursor:
            assert len(pages) < 10
            page = await self.get(cursor)
            pages.append(ids(page))
            cursor = page.next_cursor
        return pages


def ids(page: SearchResponse) -> list[int]:
    return [item.id for item in page.items]


async def ranked_ids(engine: AsyncEngine, page: SearchResponse) -> list[int]:
    return list(
        await scalar(
            engine, "SELECT ranked_ids FROM search_logs WHERE id=:id", id=page.search_log_id
        )
    )


async def refused(pager: Pager, cursor: str | None) -> None:
    assert cursor
    with pytest.raises(HTTPException) as caught:
        await pager.get(cursor)
    assert (caught.value.status_code, caught.value.detail) == (422, "invalid_cursor")


async def _expire(engine: AsyncEngine, jobs: list[int]) -> None:
    await run(engine, "UPDATE jobs SET status='expired' WHERE id=ANY(:ids)", ids=jobs)


SURFACES = ["guest", "search", "feed"]


def _pager(surface: str, engine: AsyncEngine, client: TestClient) -> Pager:
    if surface == "guest":
        return Pager(engine)
    return Pager(engine, approve(client)[0], feed=surface == "feed")


CHANGES = [
    (surface, change)
    for surface in SURFACES
    for change in ("new jobs", "weights", "mmr", "duplicate", "feedback")
    if (surface, change) != ("guest", "feedback")
]


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize(("surface", "change"), CHANGES)
async def test_changes_between_pages_do_not_move_anything(
    surface: str,
    change: str,
    engine: AsyncEngine,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed45(engine)
    pager = _pager(surface, engine, client)
    first = await pager.get()
    ranked = await ranked_ids(engine, first)
    assert ids(first) == ranked[:20] and len(ranked) == len(set(ranked)) == 45

    cfg = ranking_config()
    if change == "new jobs":
        revision = "SELECT revision FROM search_generation"
        before = await scalar(engine, revision)
        for i in range(5):
            await add_job(
                engine,
                title="Python Backend Developer",
                skills=["Python"],
                description="python backend",
                company=f"New {i}",
                city="Bengaluru",
                country_code="IN",
                posted_days_ago=0,
            )
        assert await scalar(engine, revision) != before
    elif change == "weights":
        monkeypatch.setattr(cfg, "guest_weights", GuestWeights(rrf=0, recency=1))
        monkeypatch.setattr(cfg, "weights", ProfileWeights(sem=0, lex=0, recency=1))
    elif change == "mmr":
        monkeypatch.setattr(cfg.diversity, "mmr_lambda", 0.1)
    elif change == "duplicate":
        await run(
            engine,
            "UPDATE jobs SET canonical_job_id=:canon WHERE id=:id",
            canon=ranked[0],
            id=ranked[25],
        )
    else:
        assert pager.owner
        model = get_settings().embed_model
        await run(engine, "UPDATE jobs SET embedding_model=:m", m=model)
        # A closed job, so that learning from it hides nothing on the list.
        liked = await add_job(engine, title="Backend Engineer 30", company="Closed")
        await run(
            engine,
            "UPDATE jobs SET status='expired',embedding_model=:m WHERE id=:id",
            m=model,
            id=liked,
        )
        await act(engine, pager.owner, liked, "save")
        assert await recompute(engine, pager.owner, model)

    # The change is real: the same search run again gives another order.
    assert await ranked_ids(engine, await pager.get()) != ranked
    assert await pager.rest(first.next_cursor) == [ranked[20:40], ranked[40:]]


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize("feed", [False, True])
async def test_only_the_first_page_calls_the_model(
    feed: bool, engine: AsyncEngine, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed45(engine)
    owner, _ = approve(client)
    plain = await ranked_ids(engine, await Pager(engine, owner, feed).get())

    def respond(messages: list[MessageParam]) -> ScoreBatch:
        # The model likes the end of the shortlist best.
        return ScoreBatch(
            scores=[JobScore(job_id=i, relevance=3 if i in plain[15:20] else 0) for i in plain[:20]]
        )

    provider = FakeProvider({"ScoreBatch": respond})
    monkeypatch.setattr(ranking_config().rerank, "enabled", True)
    monkeypatch.setattr(ranking_config().diversity, "mmr_lambda", 1.0)
    pager = Pager(engine, owner, feed, LLMGateway(engine, get_settings(), provider))
    first = await pager.get()
    ranked = await ranked_ids(engine, first)
    assert not first.degraded and set(ranked[:5]) == set(plain[15:20])
    calls = len(provider.calls)
    assert calls == 1
    assert await pager.rest(first.next_cursor) == [ranked[20:40], ranked[40:]]
    assert len(provider.calls) == calls


async def _hide(how: str, engine: AsyncEngine, owner: UUID | None, jobs: list[int]) -> None:
    if how == "expired":
        await _expire(engine, jobs)
        return
    assert owner
    for job in jobs:
        if how == "saved":
            await act(engine, owner, job, "save")
        else:
            await act(engine, owner, job, "skip", "not_interested")


HIDDEN = [
    (surface, how)
    for surface in SURFACES
    for how in ("expired", "saved", "skipped")
    if surface != "guest" or how == "expired"
]


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize(("surface", "how"), HIDDEN)
async def test_a_hidden_job_leaves_a_gap_and_shifts_nothing(
    surface: str, how: str, engine: AsyncEngine, client: TestClient
) -> None:
    await _seed45(engine)
    pager = _pager(surface, engine, client)
    first = await pager.get()
    ranked = await ranked_ids(engine, first)
    gone = [ranked[3], ranked[20], ranked[25], ranked[44]]
    await _hide(how, engine, pager.owner, gone)
    pages = await pager.rest(first.next_cursor)
    assert pages == [
        [i for i in ranked[20:40] if i not in gone],
        [i for i in ranked[40:] if i not in gone],
    ]


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize(("surface", "how"), HIDDEN)
async def test_an_empty_slice_moves_on_to_the_next_open_job(
    surface: str, how: str, engine: AsyncEngine, client: TestClient
) -> None:
    await _seed45(engine)
    pager = _pager(surface, engine, client)
    first = await pager.get()
    ranked = await ranked_ids(engine, first)
    await _hide(how, engine, pager.owner, ranked[20:40])
    assert await pager.rest(first.next_cursor) == [ranked[40:]]

    await _hide(how, engine, pager.owner, ranked[40:])
    assert first.next_cursor
    last = await pager.get(first.next_cursor)
    assert last.items == [] and last.next_cursor is None


@pytest.mark.usefixtures("clean_db")
async def test_empty_slices_are_skipped_in_one_request(engine: AsyncEngine) -> None:
    await seed_bulk(engine, 120)
    pager = Pager(engine)
    first = await pager.get()
    ranked = await ranked_ids(engine, first)
    await _expire(engine, ranked[20:75])
    page = await pager.get(first.next_cursor)
    assert ids(page) == ranked[75:80]
    assert await pager.rest(page.next_cursor) == [ranked[80:100]]


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize(("surface", "end"), [("guest", 100), ("search", 50), ("feed", 50)])
async def test_where_lists_end(
    surface: str, end: int, engine: AsyncEngine, client: TestClient
) -> None:
    await seed_bulk(engine, 130)
    pager = _pager(surface, engine, client)
    first = await pager.get()
    pages = [ids(first), *await pager.rest(first.next_cursor)]
    seen = [i for page in pages for i in page]
    assert len(seen) == len(set(seen)) == end
    assert seen == await ranked_ids(engine, first)


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize("surface", SURFACES)
async def test_the_stored_order_keeps_the_company_limit(
    surface: str, engine: AsyncEngine, client: TestClient
) -> None:
    for i in range(45):
        await add_job(
            engine,
            title=f"Backend Engineer {i}",
            skills=["Python"],
            description="python backend services",
            company=f"Co{i % 6}",
            posted_days_ago=i / 10,
        )
    pager = _pager(surface, engine, client)
    ranked = await ranked_ids(engine, await pager.get())
    async with engine.connect() as conn:
        rows = await conn.execute(text("SELECT id,company_id FROM jobs"))
        company = {row.id: row.company_id for row in rows}
    assert max(Counter(company[i] for i in ranked[:10]).values()) == 2


# --- cursors that must not work -------------------------------------------------------------


@pytest.mark.usefixtures("clean_db")
async def test_a_cursor_works_only_for_its_owner_and_surface(
    engine: AsyncEngine, client: TestClient
) -> None:
    await _seed45(engine)
    other, _ = approve(client)
    owner, headers = approve(client)  # the client is now signed in as this one
    readers = {
        "guest": Pager(engine),
        "search": Pager(engine, owner),
        "feed": Pager(engine, owner, feed=True),
        "other search": Pager(engine, other),
        "other feed": Pager(engine, other, feed=True),
    }
    cursors = {name: (await pager.get()).next_cursor for name, pager in readers.items()}
    for mine, cursor in cursors.items():
        for name, pager in readers.items():
            if name == mine:
                assert (await pager.get(cursor)).items
            else:
                await refused(pager, cursor)

    put(client, headers, preferences={"cities": ["pune"]})
    for name in ("search", "feed"):
        await refused(readers[name], cursors[name])


@pytest.mark.usefixtures("clean_db")
async def test_an_old_cursor_or_a_deleted_log_is_refused(engine: AsyncEngine) -> None:
    await _seed45(engine)
    pager = Pager(engine)
    cursor = (await pager.get()).next_cursor
    now = datetime.now(UTC)
    with time_machine.travel(now + timedelta(hours=23), tick=False):
        assert (await pager.get(cursor)).items
    with time_machine.travel(now + timedelta(hours=25), tick=False):
        await refused(pager, cursor)
    await run(engine, "DELETE FROM search_logs")
    await refused(pager, cursor)
