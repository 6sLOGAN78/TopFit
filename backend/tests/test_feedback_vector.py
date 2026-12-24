"""Rocchio feedback vector: formula, undo, debounce, lanes and erasure (RANK-09)."""

import asyncio
import json
import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.search.rank import rank
from ranker.services import erasure, feedback_vector, recommendations
from ranker.services.feedback_vector import recompute_feedback, rocchio
from ranker.services.interactions import Interaction, record
from ranker.settings import get_settings
from ranker.tasks import queue
from ranker.tasks.consumer import consume_lanes
from ranker.tasks.handlers import FAST_KINDS, build_handlers
from tests.fixtures.search.jobs_seed import add_job
from tests.test_feedback import WRITE, guest
from tests.test_personal_feed import approve

NOW = datetime(2026, 12, 23, tzinfo=UTC)
MODEL = "fake"


def axis(*hot: int) -> list[float]:
    """Unit vector over the given axes."""
    return [1 / math.sqrt(len(hot)) if i in hot else 0.0 for i in range(384)]


def aged(vector: Sequence[float], days: float = 0) -> tuple[Sequence[float], datetime]:
    return vector, NOW - timedelta(days=days)


# --- the formula ---------------------------------------------------------------------------


def test_nothing_to_learn_from():
    assert rocchio([], [], NOW) is None
    assert rocchio([aged([0.0, 0.0])], [], NOW) is None
    # 0.6 * mean(saved) - 0.3 * mean(skipped) cancels out here.
    assert rocchio([aged([1.0, 0.0])], [aged([2.0, 0.0])], NOW) is None


def test_one_save_is_that_vector_at_unit_length():
    assert rocchio([aged([3.0, 4.0], 9)], [], NOW) == pytest.approx([0.6, 0.8])
    assert rocchio([], [aged([3.0, 4.0])], NOW) == pytest.approx([-0.6, -0.8])


def test_weights():
    got = rocchio([aged([1.0, 0.0, 0.0]), aged([0.0, 1.0, 0.0], 10)], [aged([0.0, 0.0, 1.0])], NOW)
    old = 0.97**10
    raw = [0.6 / (1 + old), 0.6 * old / (1 + old), -0.3]
    assert got == pytest.approx([v / math.hypot(*raw) for v in raw])
    assert math.hypot(*(got or [])) == pytest.approx(1)


def test_time_passing_changes_nothing():
    saved, skipped = [aged([1.0, 0.0], 3), aged([0.6, 0.8], 40)], [aged([0.0, 1.0], 7)]
    first = rocchio(saved, skipped, NOW)
    assert first is not None
    assert rocchio(saved, skipped, NOW + timedelta(days=400)) == pytest.approx(first)


def test_only_the_newest_fifty_count():
    newest = [aged([1.0, 0.0], day) for day in range(50)]
    assert rocchio([aged([0.0, 1.0], 51), *newest], [], NOW) == pytest.approx([1.0, 0.0])
    assert rocchio([], [*newest, aged([0.0, 1.0], 51)], NOW) == pytest.approx([-1.0, 0.0])


# --- the stored vector ---------------------------------------------------------------------


async def job(engine: AsyncEngine, vector: Sequence[float], model: str = MODEL, **kw: Any) -> int:
    jid = await add_job(engine, title=kw.pop("title", "Engineer"), **kw)
    await run(
        engine,
        "UPDATE jobs SET embedding=CAST(:v AS vector),embedding_model=:m WHERE id=:id",
        v=json.dumps(list(vector)),
        m=model,
        id=jid,
    )
    return jid


async def run(engine: AsyncEngine, sql: str, **params: object) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(sql), params)


async def scalar(engine: AsyncEngine, sql: str, **params: object) -> Any:
    async with engine.connect() as conn:
        return await conn.scalar(text(sql), params)


async def act(
    engine: AsyncEngine, owner: UUID, job_id: int, action: str, reason: str | None = None
):
    await record(
        engine,
        owner,
        Interaction.model_validate({"job_id": job_id, "action": action, "reason": reason}),
    )


async def stored(engine: AsyncEngine, owner: UUID) -> list[float] | None:
    raw = await scalar(
        engine, "SELECT feedback_vector::text FROM user_profiles WHERE user_id=:id", id=owner
    )
    return json.loads(raw) if raw else None


async def version(engine: AsyncEngine, owner: UUID) -> int:
    return await scalar(
        engine, "SELECT feedback_version FROM user_profiles WHERE user_id=:id", id=owner
    )


async def recompute(engine: AsyncEngine, owner: UUID, model: str = MODEL) -> list[float] | None:
    await recompute_feedback(engine, owner, model, await version(engine, owner))
    return await stored(engine, owner)


async def feedback_tasks(engine: AsyncEngine) -> list[Any]:
    async with engine.connect() as conn:
        return list(
            await conn.execute(
                text("""SELECT id,payload,user_id,dedupe_key,status,
                extract(epoch FROM run_after-created_at) AS delay
                FROM tasks WHERE kind='feedback_recompute' ORDER BY id""")
            )
        )


@pytest.mark.usefixtures("clean_db")
async def test_each_change_queues_one_task(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    a = await job(engine, axis(1))
    for action in ("save", "save", "click", "unskip"):  # only the first changes anything
        await act(engine, owner, a, action)
    [task] = await feedback_tasks(engine)
    assert task.payload == {"user_id": str(owner), "version": 1}
    assert (task.user_id, task.dedupe_key) == (owner, f"feedback:{owner}:1")
    assert float(task.delay) == pytest.approx(30)
    assert await scalar(engine, "SELECT count(*) FROM interactions WHERE action='unskip'") == 0


@pytest.mark.usefixtures("clean_db")
async def test_undo_leaves_no_trace(engine: AsyncEngine, client: TestClient) -> None:
    owner, headers = guest(client)
    a, b = await job(engine, axis(1)), await job(engine, axis(2))
    await act(engine, owner, a, "save")
    assert await recompute(engine, owner) == pytest.approx(axis(1))
    await act(engine, owner, a, "unskip")  # it is saved, not skipped
    assert await version(engine, owner) == 1
    await act(engine, owner, a, "unsave")
    assert await recompute(engine, owner) is None

    skip = {"job_id": b, "action": "skip", "reason": "not_interested"}
    assert client.post(WRITE, headers=headers, json=skip).status_code == 200
    assert await recompute(engine, owner) == pytest.approx([-v for v in axis(2)])
    undo = {"job_id": b, "action": "unskip"}
    bad = client.post(WRITE, headers=headers, json=undo | {"reason": "not_interested"})
    assert bad.status_code == 422
    assert client.post(WRITE, headers=headers, json=undo).status_code == 200
    assert await recompute(engine, owner) is None
    assert await scalar(engine, "SELECT count(*) FROM job_state") == 0


@pytest.mark.usefixtures("clean_db")
async def test_what_counts(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    for n, reason in enumerate(["too_senior", "wrong_location", "wrong_stack", "job_closed"]):
        await act(engine, owner, await job(engine, axis(n)), "skip", reason)
    assert await recompute(engine, owner) is None

    await act(engine, owner, await job(engine, axis(5), model="other"), "save")
    bare = await job(engine, axis(6))
    await run(engine, "UPDATE jobs SET embedding=NULL WHERE id=:id", id=bare)
    await act(engine, owner, bare, "save")
    assert await recompute(engine, owner) is None

    expired = await job(engine, axis(7))
    await act(engine, owner, expired, "save")
    await run(engine, "UPDATE jobs SET status='expired' WHERE id=:id", id=expired)
    assert await recompute(engine, owner) == pytest.approx(axis(7))

    other, _ = guest(client)
    await act(engine, other, await job(engine, axis(8)), "save")
    assert await recompute(engine, owner) == pytest.approx(axis(7))
    assert await recompute(engine, other) == pytest.approx(axis(8))


# --- debounce ------------------------------------------------------------------------------


async def replay(
    engine: AsyncEngine, owner: UUID, jobs: list[int], at: list[float]
) -> tuple[list[float], int]:
    """Save ``jobs`` at the given seconds on a virtual clock and run each task when it is due.

    Returns when vectors were computed and how many tasks exited early.
    """
    clock = [(second, 0, jid) for second, jid in zip(at, jobs, strict=True)]
    computed: list[float] = []
    early = 0
    while clock:
        second, is_task, value = min(clock)
        clock.remove((second, is_task, value))
        if is_task:
            if await recompute_feedback(engine, owner, MODEL, value):
                computed.append(second)
            else:
                early += 1
        else:
            await act(engine, owner, value, "save")
            task = (await feedback_tasks(engine))[-1]
            clock.append((second + round(task.delay), 1, task.payload["version"]))
    return computed, early


@pytest.mark.usefixtures("clean_db")
async def test_a_burst_is_one_computation(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    jobs = [await job(engine, axis(n)) for n in range(5)]
    assert await replay(engine, owner, jobs, [0, 5, 10, 15, 25]) == ([30], 4)
    assert await stored(engine, owner) == pytest.approx(axis(0, 1, 2, 3, 4), abs=1e-4)


@pytest.mark.usefixtures("clean_db")
async def test_spread_out_saves(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    jobs = [await job(engine, axis(n)) for n in range(4)]
    assert await replay(engine, owner, jobs, [0, 20, 40, 60]) == ([30, 70], 2)
    assert await stored(engine, owner) == pytest.approx(axis(0, 1, 2, 3), abs=1e-4)


@pytest.mark.usefixtures("clean_db")
async def test_a_save_during_a_recompute_is_not_lost(
    engine: AsyncEngine, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, _ = guest(client)
    a, b = await job(engine, axis(1)), await job(engine, axis(2))
    await act(engine, owner, a, "save")
    await run(engine, "UPDATE tasks SET status='running'")
    late: list[asyncio.Task[None]] = []

    def slow(*args: Any, **kwargs: Any) -> list[float] | None:
        late.append(asyncio.create_task(act(engine, owner, b, "save")))
        return rocchio(*args, **kwargs)

    monkeypatch.setattr(feedback_vector, "rocchio", slow)
    assert await recompute_feedback(engine, owner, MODEL, 1)
    await late[0]
    monkeypatch.undo()
    assert await stored(engine, owner) == pytest.approx(axis(1))
    [_, task] = await feedback_tasks(engine)
    assert (task.status, task.payload["version"]) == ("queued", 2)
    assert await recompute_feedback(engine, owner, MODEL, 2)
    assert await stored(engine, owner) == pytest.approx(axis(1, 2), abs=1e-4)


# --- lanes and erasure ---------------------------------------------------------------------


@pytest.mark.usefixtures("clean_db")
async def test_every_kind_has_exactly_one_lane(engine: AsyncEngine) -> None:
    kinds = set(build_handlers(get_settings(), engine))
    assert FAST_KINDS == {"feedback_recompute", "memory_extract", "conversation_summary"}
    for kind in kinds | {"retired_kind"}:
        await queue.enqueue(engine, kind, {})
    fast = [t.kind for t in await queue.claim(engine, "f", 100, only=FAST_KINDS)]
    slow = [t.kind for t in await queue.claim(engine, "s", 100, skip=FAST_KINDS)]
    assert sorted(fast) == sorted(FAST_KINDS)
    assert sorted(slow) == sorted(kinds - FAST_KINDS | {"retired_kind"})


@pytest.mark.usefixtures("clean_db")
async def test_feedback_does_not_wait_for_ingest(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    await act(engine, owner, await job(engine, axis(1), get_settings().embed_model), "save")
    await run(engine, "UPDATE tasks SET run_after=now()")
    started, release, stop = asyncio.Event(), asyncio.Event(), asyncio.Event()
    running = most = 0

    async def slow_ingest(task: queue.Task) -> None:
        nonlocal running, most
        running += 1
        most = max(most, running)
        started.set()
        await release.wait()
        running -= 1

    handlers = {**build_handlers(get_settings(), engine), "ingest": slow_ingest}
    await queue.enqueue(engine, "ingest", {})
    lanes = asyncio.create_task(
        consume_lanes(engine, stop, handlers, worker_id="w", poll_seconds=0.02)
    )
    async with asyncio.timeout(10):
        await started.wait()
        for _ in range(400):
            if await stored(engine, owner):
                break
            await asyncio.sleep(0.02)
        assert await stored(engine, owner) == pytest.approx(axis(1))
        # An expired lease puts the ingest back in the queue while it is still running. Only the
        # busy lane may take it, so it cannot run twice at once.
        await run(engine, "UPDATE tasks SET locked_at=now()-interval '1 hour' WHERE kind='ingest'")
        assert await queue.reap_expired_leases(engine, 1800) == 1
        await asyncio.sleep(0.2)
        # Shutdown lets the running task finish and leaves nothing marked as running.
        stop.set()
        await asyncio.sleep(0.1)
        assert not lanes.done()
        release.set()
        await lanes
    assert most == 1
    assert await scalar(engine, "SELECT count(*) FROM tasks WHERE status='running'") == 0


@pytest.mark.usefixtures("clean_db")
async def test_erased_users_stay_erased(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    await act(engine, owner, await job(engine, axis(1)), "save")
    await recompute(engine, owner)
    [row] = await feedback_tasks(engine)
    assert await erasure.erase(engine, owner, owner)
    assert await feedback_tasks(engine) == []
    # A task that was already claimed runs after the deletion.
    task = queue.Task(row.id, "feedback_recompute", row.payload, 1, 5)
    await build_handlers(get_settings(), engine)["feedback_recompute"](task)
    assert not await recompute_feedback(engine, owner, MODEL, 99)
    for table in ("users", "user_profiles", "job_state", "interactions", "tasks"):
        assert await scalar(engine, f"SELECT count(*) FROM {table}") == 0  # noqa: S608 - fixed


@pytest.mark.usefixtures("clean_db")
async def test_migration_round_trip(engine: AsyncEngine, client: TestClient) -> None:
    from alembic import command
    from alembic.config import Config

    from tests.conftest import BACKEND_DIR

    owner, _ = guest(client)
    a = await job(engine, axis(1))
    await act(engine, owner, a, "skip", "not_interested")
    await act(engine, owner, a, "unskip")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET expires_at = now() - interval '1 day'"))
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    try:
        await asyncio.to_thread(command.downgrade, cfg, "0014")
        assert await scalar(engine, "SELECT string_agg(action,',') FROM interactions") == "skip"
    finally:
        await asyncio.to_thread(command.upgrade, cfg, "head")
    # An outdated date must not close the job at the next TTL sweep.
    assert await scalar(engine, "SELECT expires_at FROM jobs") is None
    await act(engine, owner, a, "unskip")  # nothing is skipped, and the new action is legal again
    assert await version(engine, owner) == 2


# --- scoring -------------------------------------------------------------------------------


class Feed:
    """A guest whose feed vector and jobs are laid out on known axes."""

    def __init__(self, client: TestClient, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch):
        self.client, self.engine = client, engine
        self.model = get_settings().embed_model
        self.ranked: list[tuple[Sequence[float], list[int]]] = []
        self.features: dict[int, float] = {}

        def spy(candidates: Any, user: Any, *args: Any, **kwargs: Any) -> Any:
            out = rank(candidates, user, *args, **kwargs)
            self.ranked.append((user.query_vector, [c.id for c in candidates]))
            self.features = {r.candidate.id: r.features["feedback"] for r in out}
            return out

        monkeypatch.setattr(recommendations, "rank", spy)

    async def start(self) -> UUID:
        approve(self.client)
        owner = UUID(self.client.get("/api/auth/me").json()["user"]["id"])
        await run(
            self.engine,
            "UPDATE user_profiles SET embedding=CAST(:v AS vector),embedding_model=:m",
            v=json.dumps(axis(0)),
            m=self.model,
        )
        return owner

    async def job(self, like: int, **kw: Any) -> int:
        """Equally close to the profile whatever ``like`` is."""
        company = kw.pop("company", f"Company {like}")
        jid = await job(self.engine, axis(0, like), self.model, company=company, **kw)
        # Scores differ only by age, and the variety step stretches the smallest gap. Even steps
        # keep the order independent of how fast these rows were written.
        await run(
            self.engine,
            "UPDATE jobs SET posted_at=NULL, first_seen_at="
            "date_trunc('hour', now()) - interval '1 day' + :id * interval '1 minute' WHERE id=:id",
            id=jid,
        )
        return jid

    def order(self) -> list[int]:
        response = self.client.get("/api/recommendations")
        assert response.status_code == 200, response.text
        return [item["id"] for item in response.json()["items"]]


@pytest.fixture
def feed(client: TestClient, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> Feed:
    return Feed(client, engine, monkeypatch)


@pytest.mark.usefixtures("clean_db")
async def test_saves_and_skips_change_the_order_until_undone(
    feed: Feed, engine: AsyncEngine
) -> None:
    owner = await feed.start()
    first, second, third = [await feed.job(n) for n in (1, 2, 3)]
    liked, disliked = await feed.job(1, company="Liked"), await feed.job(3, company="Disliked")
    before = feed.order()
    assert before == [disliked, liked, third, second, first]  # all equal, so newest first
    assert set(feed.features.values()) == {0.5}

    await act(engine, owner, liked, "save")
    await act(engine, owner, disliked, "skip", "not_interested")
    # Until the recompute runs, the two jobs are gone and nothing else has moved.
    assert feed.order() == [third, second, first]
    await recompute(engine, owner, feed.model)
    assert feed.order() == [first, second, third]
    assert feed.features[first] == 1 and feed.features[third] == 0
    assert 0 < feed.features[second] < 1

    await act(engine, owner, liked, "unsave")
    await act(engine, owner, disliked, "unskip")
    await recompute(engine, owner, feed.model)
    assert feed.order() == before
    assert set(feed.features.values()) == {0.5}


@pytest.mark.usefixtures("clean_db")
async def test_the_vector_never_reaches_retrieval(feed: Feed, engine: AsyncEngine) -> None:
    owner = await feed.start()
    for n in range(1, 5):
        await feed.job(n)
    await act(engine, owner, await feed.job(1, company="Saved"), "save")

    def look() -> list[tuple[Sequence[float], list[int]]]:
        feed.ranked.clear()
        feed.order()
        assert feed.client.get("/api/jobs/search?q=engineer").status_code == 200
        return list(feed.ranked)

    without = look()
    assert await recompute(engine, owner, feed.model) is not None
    assert look() == without and len(without) == 2
    assert without[0][0] == pytest.approx(axis(0))
    # A vector made by another embedding model is not comparable, so it is ignored.
    look()
    assert set(feed.features.values()) != {0.5}
    await run(engine, "UPDATE user_profiles SET feedback_vector_model='old'")
    look()
    assert set(feed.features.values()) == {0.5}


@pytest.mark.usefixtures("clean_db")
async def test_an_avoided_attribute_counts_once(feed: Feed, engine: AsyncEngine) -> None:
    owner = await feed.start()
    skipped = await feed.job(1, seniority="lead")
    alike, other = await feed.job(1, seniority="lead"), await feed.job(2, seniority="lead")
    neutral = await feed.job(3)
    await act(engine, owner, skipped, "skip", "too_senior")
    assert await recompute(engine, owner, feed.model) is None
    feed.order()
    assert feed.features == {alike: 0, other: 0, neutral: 0.5}
    # Disliking similar jobs as well cannot push the avoided ones below zero.
    await act(engine, owner, await feed.job(1, company="X"), "skip", "not_interested")
    await recompute(engine, owner, feed.model)
    feed.order()
    assert (feed.features[alike], feed.features[other]) == (0, 0)


@pytest.mark.usefixtures("clean_db")
async def test_guests_without_a_profile_are_unaffected(
    feed: Feed, engine: AsyncEngine, client: TestClient
) -> None:
    jobs = [await feed.job(n) for n in (1, 2, 3)]
    owner, _ = guest(client)
    url = "/api/jobs/search?q=engineer"
    before = [item["id"] for item in client.get(url).json()["items"]]
    await act(engine, owner, jobs[2], "click")
    await run(
        engine,
        """INSERT INTO user_profiles(user_id,feedback_vector,feedback_vector_model)
        VALUES (:id,CAST(:v AS vector),:m)""",
        id=owner,
        v=json.dumps(axis(3)),
        m=feed.model,
    )
    assert [item["id"] for item in client.get(url).json()["items"]] == before
    assert sorted(before) == jobs and feed.ranked == []
