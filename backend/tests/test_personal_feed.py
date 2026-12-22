import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.search.config import ranking_config
from tests.fixtures.search.jobs_seed import seed_bulk

pytestmark = pytest.mark.usefixtures("clean_db")
FEED = "/api/recommendations"
SEARCH = "/api/jobs/search?q=backend"
ORIGIN = "http://localhost:3000"


def approve(client: TestClient) -> dict[str, str]:
    data = client.post(
        "/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"}
    ).json()
    headers = {"Origin": ORIGIN, "X-CSRF-Token": data["csrf_token"]}
    response = client.put(
        "/api/profile",
        headers=headers,
        json={
            "profile": {"skills": ["python"], "seniority": "mid", "primary_roles": ["backend"]},
            "preferences": {"target_roles": ["backend"]},
        },
    )
    assert response.status_code == 200, response.text
    return headers


async def test_owned_results(client: TestClient, engine: AsyncEngine):
    await seed_bulk(engine, 120)
    assert client.get(FEED).status_code == 401
    headers = approve(client)
    first = client.get(FEED).json()
    assert len(first["items"]) == 20 and first["items"][0]["fit_label"]
    params = {"cursor": first["next_cursor"]}
    second = client.get(FEED, params=params).json()
    assert second["items"][0]["reasons"]
    assert client.post(
        "/api/interactions",
        headers=headers,
        json={"job_id": second["items"][0]["id"], "action": "save"},
    ).is_success
    replay = client.get(FEED, params=params).json()
    assert replay["items"][0]["position"] == 22
    assert client.post(
        "/api/interactions",
        headers=headers,
        json={
            "job_id": replay["items"][0]["id"],
            "action": "save",
            "position": 22,
            "search_log_id": first["search_log_id"],
        },
    ).is_success
    assert len({r["id"] for page in (first, second) for r in page["items"]}) == 40
    assert client.get("/api/jobs/search", params={**params, "q": "backend"}).status_code == 422
    assert client.put(
        "/api/profile", headers=headers, json={"preferences": {"cities": ["pune"]}}
    ).is_success
    assert client.get(FEED, params=params).status_code == 422
    assert client.get(FEED).json()["items"][0]["city"] == "Pune"
    assert all(
        i["city"] == "Bengaluru" for i in client.get(SEARCH + "&city=Bengaluru").json()["items"]
    )
    client.cookies.clear()
    approve(client)
    assert client.get(FEED, params=params).status_code == 422


async def test_outage(client: TestClient, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch):
    from unittest.mock import patch

    from ranker.search.rank import rank
    from ranker.services import recommendations
    from ranker.services.rerank import RerankResult

    calls: list[int] = []

    async def fail(**kwargs):  # type: ignore[no-untyped-def]
        calls.append(len(kwargs["jobs"]))
        return RerankResult({}, True, "timeout")

    monkeypatch.setattr(recommendations, "rerank", fail)
    monkeypatch.setattr(ranking_config().rerank, "enabled", True)
    await seed_bulk(engine, 120)
    approve(client)
    for path in (FEED, SEARCH):
        with patch.object(recommendations, "rank", wraps=rank) as ranking:
            response = client.get(path).json()
            assert len(ranking.call_args.args[0]) == 100
            assert len(rank(*ranking.call_args.args, **ranking.call_args.kwargs)) == 50
        assert response["degraded"] and response["items"][0]["reasons"]
    assert calls == [20, 20]
