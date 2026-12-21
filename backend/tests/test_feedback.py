import asyncio
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.search.config import ranking_config
from ranker.search.rank import ProfileCandidate, RankUser, rank
from ranker.services.interactions import Interaction, load_feedback, record
from ranker.services.preferences import FeedbackState
from ranker.services.rerank_cache import PostgresRerankCache
from tests.fixtures.search.jobs_seed import add_job

pytestmark = pytest.mark.usefixtures("clean_db")
WRITE = "/api/interactions"
ORIGIN = "http://localhost:3000"


def guest(client: TestClient) -> tuple[UUID, dict[str, str]]:
    client.cookies.clear()
    data = client.post(
        "/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"}
    ).json()
    return UUID(data["user"]["id"]), {"Origin": ORIGIN, "X-CSRF-Token": data["csrf_token"]}


async def test_save(engine: AsyncEngine, client: TestClient) -> None:
    owner, h = guest(client)
    a, b = [await add_job(engine, title=title) for title in ["One", "Two"]]
    save = Interaction(job_id=a, action="save")
    await asyncio.gather(record(engine, owner, save), record(engine, owner, save))
    assert client.post(WRITE, headers=h, json={"job_id": b, "action": "save"}).status_code == 200
    async with engine.begin() as c:
        assert await c.scalar(text("SELECT count(*) FROM interactions")) == 2
        await c.execute(text("UPDATE jobs SET status='expired' WHERE id=:i"), {"i": a})
    first = client.get("/api/saved?limit=1").json()
    assert [i["id"] for i in first["items"]] == [b]
    page = f"/api/saved?cursor={first['next_cursor']}"
    last = client.get(page).json()
    assert last["items"][0]["closed"] and last["items"][0]["id"] == a
    assert last["next_cursor"] is None
    guest(client)
    assert client.get("/api/saved").json()["items"] == []
    assert client.get(page).status_code == 404


async def test_skip(engine: AsyncEngine, client: TestClient) -> None:
    owner, h = guest(client)
    reasons = ["too_senior", "wrong_location", "wrong_stack", "job_closed", "not_interested"]
    for reason in reasons:
        job = await add_job(
            engine, title="Test", city="Pune", seniority="lead", skills=["python", "java"]
        )
        data = {"action": "skip", "job_id": job, "reason": reason}
        for _ in range(2):
            assert client.post(WRITE, headers=h, json=data).json()["reason"] == reason
    async with engine.begin() as c:
        state = await load_feedback(c, owner)
        assert state.avoided_cities == {"Pune"}
        assert state.avoided_seniority == {"lead"}
        assert state.avoided_skills == {"java", "python"}
        assert len(state.skipped_ids) == 5
        assert await c.scalar(text("SELECT count(*) FROM jobs WHERE status='active'")) == 5
        assert await c.scalar(text("SELECT feedback_version FROM user_profiles")) == 5

    def order(feedback: FeedbackState) -> list[int]:
        now = datetime.now(UTC)
        candidates = [
            ProfileCandidate(10, "a", now, seniority="lead", cities=["Delhi"]),
            ProfileCandidate(11, "b", now, seniority="mid", cities=["Pune"]),
            ProfileCandidate(12, "c", now, seniority="mid", cities=["Delhi"], skills=["java"]),
            ProfileCandidate(13, "d", now, seniority="mid", cities=["Delhi"]),
        ]
        user = RankUser(
            now,
            avoided_cities=feedback.avoided_cities,
            avoided_seniority=feedback.avoided_seniority,
            avoided_skills=feedback.avoided_skills,
        )
        return [r.candidate.id for r in rank(candidates, user, ranking_config())]

    assert order(state) == [13, 10, 11, 12]
    prefs = {"cities": ["Pune"], "seniority": ["lead"], "must_have_skills": ["java"]}
    assert client.put("/api/profile", json={"preferences": prefs}, headers=h).status_code == 200
    async with engine.connect() as c:
        changed = await load_feedback(c, owner)
        assert not changed.avoided_cities and not changed.avoided_seniority
        assert changed.avoided_skills == {"python"}
        assert changed.preference_hash != state.preference_hash
        assert order(changed) == [10, 11, 12, 13]


async def test_ownership(engine: AsyncEngine, client: TestClient) -> None:
    owner, h = guest(client)
    job = await add_job(engine, title="Backend")
    async with engine.begin() as c:
        log = await c.scalar(
            text("""
          INSERT INTO search_logs(user_id,pipeline_version,results,latency_ms,ranked_ids)
          VALUES (:owner,'v','[]',1,ARRAY[:job]) RETURNING id
        """),
            {"owner": owner, "job": job},
        )
    data = {"action": "save", "job_id": job, "search_log_id": str(log), "position": 1}
    for patch in [
        {"action": "skip"},
        {"reason": "job_closed"},
        {"user_id": str(owner)},
        {"position": 0},
    ]:
        assert client.post(WRITE, headers=h, json=data | patch).status_code == 422
    assert client.post(WRITE, headers=h, json=data | {"position": 2}).status_code == 404
    assert client.post(WRITE, headers=h, json=data).status_code == 200
    _, other = guest(client)
    assert client.post(WRITE, headers=other, json=data).status_code == 404
    assert (
        client.post(WRITE, headers=other, json={"action": "save", "job_id": 9999}).status_code
        == 404
    )


async def test_cache(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    other, _ = guest(client)
    job = await add_job(engine, title="Backend")
    keys = {job: "a" * 64}
    await PostgresRerankCache(engine).put_many(owner, keys, {job: 3})
    fresh = PostgresRerankCache(engine)
    assert await fresh.get_many(owner, keys) == {job: 3}
    assert await fresh.get_many(other, keys) == {}
    assert await fresh.get_many(owner, {job: "b" * 64}) == {}
    async with engine.begin() as c:
        await c.execute(text("UPDATE rerank_cache SET expires_at=now()"))
    assert await fresh.get_many(owner, keys) == {}
