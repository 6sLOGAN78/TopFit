"""Phase 4 browser API journey with real Postgres and no network model calls."""

import json
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.llm.client import LLMGateway
from ranker.llm.providers import MessageParam
from ranker.llm.providers.fake import FakeProvider
from ranker.llm.rerank_schema import JobScore, ScoreBatch
from ranker.llm.schemas import CandidateProfile
from ranker.search.config import ranking_config
from ranker.services.erasure import OWNED_TABLES
from tests.fixtures.search.jobs_seed import seed_bulk

pytestmark = pytest.mark.usefixtures("clean_db")
ORIGIN = "http://localhost:3000"
SEARCH = "/api/jobs/search?q=backend&auto=false"
FEED = "/api/recommendations"
PROFILE = "/api/profile"
UPLOAD = PROFILE + "/resume"


def guest(client: TestClient) -> tuple[UUID, dict[str, str]]:
    client.cookies.clear()
    result = client.post(
        "/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"}
    ).json()
    return UUID(result["user"]["id"]), {"Origin": ORIGIN, "X-CSRF-Token": result["csrf_token"]}


def score(messages: list[MessageParam]) -> ScoreBatch:
    jobs = json.loads(str(messages[0]["content"]))["jobs"]
    return ScoreBatch(scores=[JobScore(job_id=j["job_id"], relevance=2) for j in jobs])


@pytest.fixture
def provider(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> FakeProvider:
    assert isinstance(client.app, FastAPI)
    state = client.app.state
    fake = FakeProvider(
        {
            "ScoreBatch": score,
            "CandidateProfile": lambda _: CandidateProfile(
                full_name="Private Person",
                headline="Engineer",
                years_experience=2,
                seniority="junior",
                skills=["python"],
                primary_roles=["backend"],
                location=None,
            ),
        }
    )
    state.gateway = LLMGateway(state.engine, state.settings, fake)
    monkeypatch.setattr(ranking_config().rerank, "enabled", True)
    return fake


async def test_journey(client: TestClient, engine: AsyncEngine, provider: FakeProvider) -> None:
    await seed_bulk(engine, 110)
    anonymous = client.get(SEARCH).json()
    assert anonymous["items"] and not provider.calls
    other, headers = guest(client)
    token = client.cookies["rk_session"]
    assert client.put(
        PROFILE, headers=headers, json={"profile": {"seniority": "lead", "skills": ["sql"]}}
    ).is_success
    owner, h = guest(client)
    draft = client.post(
        UPLOAD, headers=h, files={"file": ("cv.txt", b"Synthetic resume marker. Python backend.")}
    ).json()
    assert client.get(PROFILE).json()["profile"] is None
    profile = draft["profile"]
    profile["seniority"] = "mid"
    approved = client.put(
        PROFILE, headers=h, json={"profile": profile, "preferences": {"target_roles": ["backend"]}}
    ).json()
    assert approved["profile"]["seniority"] == "mid" and approved["has_resume"]
    for path in (SEARCH, FEED):
        before = len(provider.calls)
        cold = client.get(path).json()
        assert not cold["degraded"] and cold["items"][0]["reasons"]
        assert len(provider.calls) == before + 1
        warm = client.get(path).json()
        assert not warm["degraded"]
        # Recency contributions change with wall time. Compare visible ordering and explanations.
        for field in ("id", "fit_label", "reasons"):
            assert [i[field] for i in warm["items"]] == [i[field] for i in cold["items"]]
        assert len(provider.calls) == before + 1
    selected = [r["id"] for r in cold["items"][:2]]
    for position, action in enumerate(("save", "skip"), 1):
        event = {
            "job_id": selected[position - 1],
            "action": action,
            "position": position,
            "search_log_id": cold["search_log_id"],
            "reason": "wrong_location" if position == 2 else None,
        }
        assert client.post("/api/interactions", headers=h, json=event).is_success
    assert [r["id"] for r in client.get("/api/saved").json()["items"]] == selected[:1]
    updated = client.get(FEED).json()
    assert updated["items"] and not set(selected).intersection(r["id"] for r in updated["items"])
    for call in provider.calls[1:]:
        assert call["schema"] is ScoreBatch
        assert "Private Person" not in str(call) and "Synthetic resume marker" not in str(call)
    assert client.delete(UPLOAD, headers=h).status_code == 204
    remaining = client.get(PROFILE).json()
    assert not remaining["has_resume"] and remaining["profile"] == approved["profile"]
    assert (
        client.request(
            "DELETE", "/api/auth/account", headers=h, json={"confirm": "DELETE"}
        ).status_code
        == 204
    )
    assert client.get(PROFILE).status_code == 401
    async with engine.connect() as conn:
        for table in OWNED_TABLES:
            column = "id" if table == "users" else "user_id"
            stmt = text(f"SELECT count(*) FROM {table} WHERE {column}=:owner")  # noqa: S608 - fixed registry
            assert await conn.scalar(stmt, {"owner": owner}) == 0, table
        assert await conn.scalar(text("SELECT sum(cost_usd) FROM llm_monthly_spend"))
    client.cookies.clear()
    client.cookies.set("rk_session", token)
    assert UUID(client.get("/api/auth/me").json()["user"]["id"]) == other
    assert client.get(PROFILE).json()["profile"]["skills"] == ["sql"]
    assert client.get("/api/saved").json()["items"] == []


@pytest.mark.parametrize("failure", ["timeout", "invalid", "80%", "100%"])
async def test_degraded_journey(
    client: TestClient,
    engine: AsyncEngine,
    provider: FakeProvider,
    failure: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await seed_bulk(engine, 45)
    _, h = guest(client)
    assert client.put(
        PROFILE, headers=h, json={"profile": {"seniority": "mid", "skills": ["python"]}}
    ).is_success
    cfg = ranking_config().rerank
    monkeypatch.setattr(cfg, "enabled", False)
    expected = {path: client.get(path).json()["items"] for path in (SEARCH, FEED)}
    monkeypatch.setattr(cfg, "enabled", True)
    if failure == "timeout":
        provider.responses["ScoreBatch"] = TimeoutError()
    elif failure == "invalid":
        provider.responses["ScoreBatch"] = lambda _: ScoreBatch(
            scores=[JobScore.model_construct(job_id=1, relevance=9)]
        )
    else:
        async with engine.begin() as conn:
            await conn.execute(
                text("""INSERT INTO llm_monthly_spend VALUES
            (date_trunc('month',now() AT TIME ZONE 'UTC')::date,:amount)"""),
                {"amount": 4 if failure == "80%" else 5},
            )
    for path in (SEARCH, FEED):
        result = client.get(path)
        assert result.status_code == 200
        body = result.json()
        assert body["degraded"] and body["items"][0]["reasons"]
        assert [r["id"] for r in body["items"]] == [r["id"] for r in expected[path]]
    assert len(provider.calls) == (0 if failure.endswith("%") else 2)
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM rerank_cache")) == 0
