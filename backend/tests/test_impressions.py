"""Seen and opened jobs: ownership, dedupe, limits, retention and CTR@10 (UI-15)."""

import asyncio
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.services.admin_stats import online
from ranker.services.impressions import record_impressions
from ranker.services.interactions import Interaction, record
from ranker.worker.scheduler import prune_search_state
from tests.fixtures.search.jobs_seed import add_job
from tests.test_feedback import ORIGIN, WRITE, guest

pytestmark = pytest.mark.usefixtures("clean_db")
URL = "/api/interactions/impressions"


async def _rows(engine: AsyncEngine, sql: str, **params: Any) -> list[tuple[Any, ...]]:
    async with engine.begin() as conn:
        result = await conn.execute(text(sql), params)
        return [tuple(r) for r in result] if result.returns_rows else []


async def _jobs(engine: AsyncEngine, count: int) -> list[int]:
    return [await add_job(engine, title=f"Job {i}") for i in range(count)]


async def _log(engine: AsyncEngine, owner: UUID | None, ranked: list[int]) -> UUID:
    rows = await _rows(
        engine,
        """INSERT INTO search_logs(user_id,pipeline_version,results,latency_ms,ranked_ids)
        VALUES (:owner,'v','[]',1,:ranked) RETURNING id""",
        owner=owner,
        ranked=ranked,
    )
    return rows[0][0]


async def _seen(engine: AsyncEngine) -> list[tuple[Any, ...]]:
    return await _rows(
        engine, "SELECT search_log_id,job_id,user_id,position FROM job_impressions ORDER BY 4"
    )


def _post(client: TestClient, headers: dict[str, str], log: object, ids: list[int]) -> Any:
    return client.post(URL, headers=headers, json={"search_log_id": str(log), "job_ids": ids})


async def test_batch_is_stored_once_with_the_ranked_position(
    engine: AsyncEngine, client: TestClient
) -> None:
    owner, h = guest(client)
    a, b, c, d = await _jobs(engine, 4)
    log = await _log(engine, owner, [c, d, a, b])
    for ids in ([a, b, c], [a, b, c], [b, b, c]):
        response = _post(client, h, log, ids)
        assert response.status_code == 204 and response.content == b""
        assert response.headers["cache-control"] == "no-store"
    assert await _seen(engine) == [(log, c, owner, 1), (log, a, owner, 3), (log, b, owner, 4)]
    # Another search is another chance to be seen.
    again = await _log(engine, owner, [a])
    assert _post(client, h, again, [a]).status_code == 204
    assert len(await _seen(engine)) == 4


async def test_only_the_five_columns_are_stored(engine: AsyncEngine) -> None:
    columns = await _rows(
        engine,
        "SELECT column_name FROM information_schema.columns WHERE table_name='job_impressions'",
    )
    assert {c for (c,) in columns} == {"search_log_id", "job_id", "user_id", "position", "seen_at"}


async def test_foreign_and_unknown_targets_look_the_same(
    engine: AsyncEngine, client: TestClient
) -> None:
    other, _ = guest(client)
    _, h = guest(client)
    a, b = await _jobs(engine, 2)
    foreign = await _log(engine, other, [a])
    anonymous = await _log(engine, None, [a])
    answers = [_post(client, h, log, [a]) for log in (foreign, anonymous, uuid4())]
    owner, h = guest(client)
    mine = await _log(engine, owner, [a])
    answers += [_post(client, h, mine, ids) for ids in ([a, b], [a, 999_999])]
    assert [r.status_code for r in answers] == [404] * 5
    bodies = [r.json()["error"] for r in answers]
    assert all(b["message"] == "unknown_target" for b in bodies)
    assert len({(b["code"], str(b.get("details"))) for b in bodies}) == 1
    assert await _seen(engine) == []


async def test_bad_bodies(engine: AsyncEngine, client: TestClient) -> None:
    owner, h = guest(client)
    ids = await _jobs(engine, 1)
    log = await _log(engine, owner, ids)
    good = {"search_log_id": str(log), "job_ids": ids}
    for patch in (
        {"job_ids": []},
        {"job_ids": ids * 51},
        {"job_ids": [0]},
        {"job_ids": [2**63]},
        {"job_ids": ["1"]},
        {"position": 1},
        {"user_id": str(owner)},
        {"search_log_id": "x"},
        {"search_log_id": None},
    ):
        assert client.post(URL, headers=h, json=good | patch).status_code == 422, patch
    assert await _seen(engine) == []
    assert client.post(URL, headers=h, json=good | {"job_ids": ids * 50}).status_code == 204


async def test_browser_boundary(engine: AsyncEngine, client: TestClient) -> None:
    owner, h = guest(client)
    ids = await _jobs(engine, 1)
    log = await _log(engine, owner, ids)
    assert _post(client, {"Origin": ORIGIN}, log, ids).status_code == 403
    assert _post(client, h | {"Origin": "https://example.com"}, log, ids).status_code == 403
    client.cookies.clear()
    assert _post(client, h, log, ids).status_code in {401, 403}
    assert await _seen(engine) == []


async def test_own_hourly_limit(
    engine: AsyncEngine, make_client: Callable[[dict[str, str]], TestClient]
) -> None:
    client = make_client({"RATE_LIMIT_IMPRESSIONS_PER_HOUR": "2"})
    owner, h = guest(client)
    ids = await _jobs(engine, 1)
    log = await _log(engine, owner, ids)
    assert [_post(client, h, log, ids).status_code for _ in range(3)] == [204, 204, 429]
    refused = _post(client, h, log, ids)
    assert 1 <= int(refused.headers["Retry-After"]) <= 3600
    # Nothing else is slowed down, and no address is stored.
    assert client.get("/api/jobs/search", params={"q": "!!!"}).status_code == 200
    assert client.post(WRITE, headers=h, json={"job_id": ids[0], "action": "save"}).is_success
    buckets = await _rows(engine, "SELECT bucket FROM rate_limit_counters WHERE bucket LIKE 'imp%'")
    assert buckets == [(f"imp:u:{owner}",)]
    _, other = guest(client)
    assert _post(client, other, log, ids).status_code == 404


def test_default_limit_and_declared_answers(client: TestClient) -> None:
    app: Any = client.app
    assert app.state.settings.rate_limit_impressions_per_hour == 120
    responses = app.openapi()["paths"][URL]["post"]["responses"]
    assert {"204", "401", "404", "422", "429"} <= set(responses)


async def test_click_position_comes_from_the_log(engine: AsyncEngine, client: TestClient) -> None:
    owner, h = guest(client)
    a, b = await _jobs(engine, 2)
    log = await _log(engine, owner, [b, a])
    base = {"job_id": a, "search_log_id": str(log)}
    for action in ("click", "apply_click"):
        for _ in range(2):  # a repeat adds nothing
            assert client.post(WRITE, headers=h, json=base | {"action": action}).is_success
    for _ in range(2):
        assert client.post(WRITE, headers=h, json={"job_id": a, "action": "click"}).is_success
    stale = base | {"action": "click", "position": 1}
    assert client.post(WRITE, headers=h, json=stale).status_code == 404
    assert client.post(WRITE, headers=h, json=stale | {"position": 2}).is_success
    assert client.post(WRITE, headers=h, json=base | {"action": "save"}).is_success
    rows = await _rows(
        engine, "SELECT action,search_log_id,position,reason FROM interactions ORDER BY id"
    )
    assert rows == [
        ("click", log, 2, None),
        ("apply_click", log, 2, None),
        ("click", None, None, None),
        ("save", log, 2, None),
    ]
    _, other = guest(client)
    clicks = [
        client.post(WRITE, headers=other, json=base | {"action": "click", "search_log_id": log_id})
        for log_id in (str(log), str(uuid4()))
    ]
    assert [r.status_code for r in clicks] == [404, 404]
    assert clicks[0].json()["error"]["message"] == clicks[1].json()["error"]["message"]


async def test_concurrent_repeats(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    ids = await _jobs(engine, 5)
    log = await _log(engine, owner, ids)
    click = Interaction(job_id=ids[0], action="click", search_log_id=log)
    await asyncio.gather(
        record_impressions(engine, owner, log, ids),
        record_impressions(engine, owner, log, ids[::-1]),
        record(engine, owner, click),
        record(engine, owner, click),
    )
    assert len(await _seen(engine)) == 5
    assert await _rows(engine, "SELECT count(*) FROM interactions") == [(1,)]


async def test_impression_is_not_an_interaction(engine: AsyncEngine, client: TestClient) -> None:
    _, h = guest(client)
    ids = await _jobs(engine, 1)
    body = {"job_id": ids[0], "action": "impression"}
    assert client.post(WRITE, headers=h, json=body).status_code == 422


async def test_feedback_is_untouched(engine: AsyncEngine, client: TestClient) -> None:
    owner, h = guest(client)
    ids = await _jobs(engine, 2)
    log = await _log(engine, owner, ids)
    client.post(WRITE, headers=h, json={"job_id": ids[0], "action": "save"})
    before = await _rows(engine, "SELECT * FROM user_profiles")
    tasks = await _rows(engine, "SELECT count(*) FROM tasks")
    assert _post(client, h, log, ids).status_code == 204
    click = {"job_id": ids[1], "action": "click", "search_log_id": str(log)}
    assert client.post(WRITE, headers=h, json=click).is_success
    assert await _rows(engine, "SELECT * FROM user_profiles") == before
    assert await _rows(engine, "SELECT count(*) FROM tasks") == tasks
    assert await _rows(engine, "SELECT count(*) FROM job_state") == [(1,)]


async def test_rows_leave_with_their_log(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    ids = await _jobs(engine, 2)
    old, new = [await _log(engine, owner, ids) for _ in range(2)]
    for log in (old, new):
        await record_impressions(engine, owner, log, ids)
        for action in ("click", "apply_click", "save"):
            event = Interaction.model_validate(
                {"job_id": ids[0], "action": action, "search_log_id": log}
            )
            await record(engine, owner, event)
    await _rows(
        engine,
        "UPDATE search_logs SET created_at=now()-interval '91 days' WHERE id=:id",
        id=old,
    )
    await _rows(
        engine,
        """UPDATE interactions SET created_at=now()-interval '91 days'
        WHERE search_log_id=:id""",
        id=old,
    )
    await prune_search_state(engine)
    assert {row[0] for row in await _seen(engine)} == {new}
    # Old opens go too; the saved job stays saved.
    rows = await _rows(engine, "SELECT action,search_log_id FROM interactions ORDER BY id")
    assert rows == [("save", None), ("click", new), ("apply_click", new)]
    assert await _rows(engine, "SELECT count(*) FROM job_state") == [(1,)]


async def test_ctr_at_10(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    ids = await _jobs(engine, 12)
    log = await _log(engine, owner, ids)
    async with engine.connect() as conn:
        ctr = (await online(conn, 7)).ctr_at_10
    assert (ctr.count, ctr.seen, ctr.rate) == (0, 0, None)
    await record_impressions(engine, owner, log, ids)
    # Older rows may hold repeats, so the query must not rely on record() dropping them.
    for job, action, position, logged in (
        (ids[0], "click", 1, log),
        (ids[0], "click", 1, log),
        (ids[4], "click", 5, log),
        (ids[4], "apply_click", 5, log),
        (ids[10], "click", 11, log),  # below the top 10
        (ids[1], "save", 2, log),  # not an open
        (ids[2], "click", None, None),  # not from a list
    ):
        await _rows(
            engine,
            """INSERT INTO interactions(user_id,job_id,action,position,search_log_id)
            VALUES (:owner,:job,:action,:position,:log)""",
            owner=owner,
            job=job,
            action=action,
            position=position,
            log=logged,
        )
    async with engine.connect() as conn:
        ctr = (await online(conn, 7)).ctr_at_10
    assert (ctr.count, ctr.seen) == (2, 10)


async def test_real_lists_can_be_tracked(engine: AsyncEngine, client: TestClient) -> None:
    _, h = guest(client)
    await _jobs(engine, 3)
    page = client.get("/api/jobs/search", params={"q": "job"}).json()
    ids = [item["id"] for item in page["items"]]
    assert len(ids) == 3
    assert _post(client, h, page["search_log_id"], ids).status_code == 204
    assert [(row[1], row[3]) for row in await _seen(engine)] == [
        (job, i) for i, job in enumerate(ids, 1)
    ]
