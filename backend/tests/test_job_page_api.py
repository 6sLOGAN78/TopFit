"""GET /api/jobs/{job_id}: full description plus a match breakdown for its owner only."""

import json
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.search.config import ranking_config
from tests.fixtures.search.jobs_seed import add_job
from tests.test_personal_feed import ORIGIN, approve

pytestmark = pytest.mark.usefixtures("clean_db")

ABSOLUTE = {"skill", "role", "seniority", "location", "salary", "recency", "pref"}


async def _run(engine: AsyncEngine, sql: str, **params: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(sql), params)


async def _job(engine: AsyncEngine, **values: Any) -> int:
    values = {"title": "Backend Engineer", "description": "python backend services", **values}
    return await add_job(engine, skills=["Python", "Kafka"], seniority="mid", **values)


def _get(client: TestClient, job_id: int, log_id: object = None) -> dict[str, Any]:
    params = {"search_log_id": str(log_id)} if log_id else {}
    response = client.get(f"/api/jobs/{job_id}", params=params)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    return response.json()


def _search(client: TestClient) -> str:
    log_id = client.get("/api/jobs/search", params={"q": "python backend"}).json()["search_log_id"]
    assert log_id
    return log_id


def _stable(body: dict[str, Any]) -> dict[str, Any]:
    """Freshness decays between two requests, so round it away."""
    for feature in (body["match"] or {"features": []})["features"]:
        feature["contribution"] = round(feature["contribution"], 5)
    return body


async def test_open_job_without_a_session(client: TestClient, engine: AsyncEngine) -> None:
    job_id = await _job(engine, description="First line\n\nSecond line " + "x" * 5000)
    body = _get(client, job_id)
    assert body["job"]["id"] == job_id and body["job"]["title"] == "Backend Engineer"
    assert body["description"] == "First line\n\nSecond line " + "x" * 5000
    assert body["description_truncated"] is False
    assert body["status"] == "open"
    assert body["canonical_id"] == job_id
    assert [s["job_id"] for s in body["sources"]] == [job_id]
    assert body["sources"][0]["source_display_name"] == "Remotive"
    assert body["match"] is None


async def test_own_search_shows_the_stored_contributions(
    client: TestClient, engine: AsyncEngine
) -> None:
    job_id = await _job(engine)
    await _job(engine, title="Python Developer", company="Other")
    approve(client)
    log_id = _search(client)
    async with engine.connect() as conn:
        results = await conn.scalar(
            text("SELECT results FROM search_logs WHERE id=CAST(:id AS uuid)"), {"id": log_id}
        )
    stored = next(r["evidence"] for r in results if r["job_id"] == job_id)
    match = _get(client, job_id, log_id)["match"]
    assert match["basis"] == "search" and match["omitted"] == []
    assert {f["name"]: f["contribution"] for f in match["features"]} == stored[
        "feature_contributions"
    ]
    for key in ("fit_label", "reasons", "missing_skills", "concerns"):
        assert match[key] == stored[key]
    weights = ranking_config().weights.normalized()
    assert {f["name"]: f["maximum"] for f in match["features"]} == weights

    # Weights may have changed since an older ranking, so no maximum is claimed for it.
    await _run(engine, "UPDATE search_logs SET pipeline_version='older'")
    older = _get(client, job_id, log_id)["match"]
    assert older["basis"] == "search"
    assert {f["maximum"] for f in older["features"]} == {None}


async def test_unusable_log_ids_look_like_a_missing_one(
    client: TestClient, engine: AsyncEngine
) -> None:
    job_id = await _job(engine)
    approve(client)
    owned = _search(client)
    assert _get(client, job_id, owned)["match"]["basis"] == "search"
    owner_cookies = dict(client.cookies)
    unlisted = await _job(engine, title="Added later", company="Later")

    client.cookies.clear()  # no session
    assert _get(client, job_id, owned) == _get(client, job_id, uuid4()) == _get(client, job_id)

    client.post("/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"})
    assert _get(client, job_id, owned) == _get(client, job_id, uuid4()) == _get(client, job_id)

    client.cookies.clear()  # another person, with a profile
    approve(client)
    foreign = _stable(_get(client, job_id, owned))
    assert foreign["match"]["basis"] == "profile"
    assert foreign == _stable(_get(client, job_id, uuid4())) == _stable(_get(client, job_id))

    client.cookies.clear()
    client.cookies.update(owner_cookies)
    assert _get(client, unlisted, owned)["match"]["basis"] == "profile"
    await _run(engine, "DELETE FROM search_logs")
    assert _get(client, job_id, owned)["match"]["basis"] == "profile"


async def test_profile_basis_has_only_absolute_features(
    client: TestClient, engine: AsyncEngine
) -> None:
    job_id = await _job(engine)
    headers = approve(client)
    async with engine.connect() as conn:
        before = await conn.scalar(text("SELECT count(*) FROM search_logs"))
    # A saved job is hidden from lists, but its own page still explains it.
    saved = client.post(
        "/api/interactions", headers=headers, json={"job_id": job_id, "action": "save"}
    )
    assert saved.is_success
    match = _get(client, job_id)["match"]
    assert match["basis"] == "profile" and match["fit_label"] is None
    assert {f["name"] for f in match["features"]} == ABSOLUTE
    assert match["omitted"] == ["sem", "lex", "feedback"]
    assert match["missing_skills"] == ["kafka"]
    weights = ranking_config().weights.normalized()
    for feature in match["features"]:
        assert feature["maximum"] == weights[feature["name"]]
        assert 0 <= feature["contribution"] <= feature["maximum"]
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM search_logs")) == before


async def test_role_is_left_out_when_it_cannot_be_compared(
    client: TestClient, engine: AsyncEngine
) -> None:
    job_id = await _job(engine)
    approve(client)
    client.app.state.embedder = None  # type: ignore[attr-defined]
    match = _get(client, job_id)["match"]
    assert match["omitted"] == ["sem", "lex", "feedback", "role"]
    assert {f["name"] for f in match["features"]} == ABSOLUTE - {"role"}


async def test_closed_removed_and_unknown(client: TestClient, engine: AsyncEngine) -> None:
    job_id = await _job(engine)
    approve(client)
    log_id = _search(client)
    await _run(engine, "UPDATE jobs SET status='expired' WHERE id=:id", id=job_id)
    closed = _get(client, job_id)
    assert closed["status"] == "closed" and closed["description"]
    assert closed["match"] is None and closed["sources"] == []
    assert _get(client, job_id, log_id)["match"]["basis"] == "search"
    await _run(engine, "UPDATE jobs SET status='removed' WHERE id=:id", id=job_id)
    for missing in (job_id, 999_999):
        response = client.get(f"/api/jobs/{missing}")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
        assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("job_id", ["abc", "0", "-1", "1.5", str(2**63), "9" * 40])
def test_bad_ids(client: TestClient, job_id: str) -> None:
    assert client.get(f"/api/jobs/{job_id}").status_code == 422


def test_search_route_still_wins(client: TestClient) -> None:
    response = client.get("/api/jobs/search", params={"q": "python"})
    assert response.status_code == 200 and "items" in response.json()


async def test_duplicate_lists_its_open_group(client: TestClient, engine: AsyncEngine) -> None:
    canonical = await _job(engine, source="greenhouse")
    twin = await _job(engine, source="hn", title="Backend Engineer (HN)")
    gone = await _job(engine, source="lever")
    await _run(engine, "UPDATE jobs SET dedupe_key='same'")
    await _run(engine, "UPDATE jobs SET canonical_job_id=:c WHERE id=:t", c=canonical, t=twin)
    await _run(engine, "UPDATE jobs SET status='expired' WHERE id=:id", id=gone)
    body = _get(client, twin)
    assert body["job"]["title"] == "Backend Engineer (HN)"
    assert body["canonical_id"] == canonical
    assert [(s["job_id"], s["source_display_name"]) for s in body["sources"]] == [
        (canonical, "Greenhouse"),
        (twin, "Hacker News"),
    ]
    assert all(s["url"].startswith("https://jobs.test/") for s in body["sources"])
    # The closed listing still points to the ones that are open.
    assert [s["job_id"] for s in _get(client, gone)["sources"]] == [canonical, twin]


async def test_control_and_bidi_characters_are_removed(
    client: TestClient, engine: AsyncEngine
) -> None:
    hostile = (
        "a\u202eb\u2066c\u200fd\u061ce\x07f\x85g\r\nh\ti\u2028j <b>k</b> \U0001f469\u200d\U0001f4bb"
    )
    job_id = await _job(engine, title="Dev\u202eeloper", company="Ac\u2067me", description=hostile)
    body = _get(client, job_id)
    assert body["description"] == "abcdefg\nh\ti\nj <b>k</b> \U0001f469\u200d\U0001f4bb"
    assert body["job"]["title"] == "Developer" and body["job"]["company"] == "Acme"


async def test_truncated_flag(client: TestClient, engine: AsyncEngine) -> None:
    job_id = await _job(engine)
    await _run(engine, "UPDATE jobs SET description_truncated=true")
    assert _get(client, job_id)["description_truncated"] is True
    assert "embedding" not in json.dumps(_get(client, job_id))
