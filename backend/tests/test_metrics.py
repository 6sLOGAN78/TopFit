"""OPS-06: every number is counted once, and no label says who did what."""

import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import respx
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from ranker import metrics
from ranker.ingest.pipeline import run_ingest
from ranker.llm.client import LLMGateway
from ranker.llm.errors import BudgetExceeded, LLMUnavailable
from ranker.llm.providers.fake import FakeProvider
from ranker.observability import RequestLogMiddleware
from ranker.search.service import SearchRequest, search
from ranker.settings import Settings, get_settings
from tests.fixtures.search.jobs_seed import seed_decoys

BACKEND_DIR = Path(__file__).resolve().parent.parent
CADDYFILE = BACKEND_DIR.parent / "deploy" / "Caddyfile"
MODEL = "claude-haiku-5-5"


def _value(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def _family_total(name: str) -> float:
    return sum(s.value for family in REGISTRY.collect() for s in family.samples if s.name == name)


# --- HTTP -------------------------------------------------------------------------------


def test_job_ids_share_one_route_label(client: TestClient) -> None:
    labels = {"method": "GET", "route": "/api/jobs/{job_id}", "status": "404"}
    before = _value("http_requests_total", **labels)
    for job_id in (987654321, 987654322):
        assert client.get(f"/api/jobs/{job_id}").status_code == 404
    assert _value("http_requests_total", **labels) == before + 2
    assert "98765432" not in client.get("/metrics").text


def test_unknown_paths_and_methods_share_one_label(client: TestClient) -> None:
    before = _value("http_requests_total", method="OTHER", route="unmatched", status="404")
    client.get("/wp-admin/canary-path")
    client.request("BREW", "/canary-path")
    after = _value("http_requests_total", method="OTHER", route="unmatched", status="404")
    assert after == before + 1
    body = client.get("/metrics").text
    assert "canary-path" not in body
    assert "BREW" not in body


def test_a_crash_is_counted_as_500() -> None:
    router = APIRouter()

    @router.get("/chat")
    async def chat() -> None:  # pyright: ignore[reportUnusedFunction]
        raise RuntimeError("boom")

    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.add_middleware(RequestLogMiddleware)
    before = _value("http_requests_total", method="GET", route="/api/chat", status="500")
    TestClient(app, raise_server_exceptions=False).get("/api/chat")
    after = _value("http_requests_total", method="GET", route="/api/chat", status="500")
    assert after == before + 1


@pytest.mark.parametrize(
    ("path", "template", "label"),
    [
        ("/api/chat", "/chat", "/api/chat"),
        ("/api/jobs/7", "/jobs/{job_id}", "/api/jobs/{job_id}"),
        ("/api/docs", "/api/docs", "/api/docs"),
        ("/metrics", "/metrics", "/metrics"),
        ("/api/nope", None, "unmatched"),
    ],
)
def test_route_label(path: str, template: str | None, label: str) -> None:
    assert metrics.route_label(path, template) == label


@pytest.mark.usefixtures("clean_db")
def test_no_label_says_who_did_what(client: TestClient) -> None:
    owner = uuid.uuid4()
    client.get("/api/jobs/search", params={"q": "canaryquery python"})
    client.get("/api/jobs/search", params={"q": "canary.person@example.com"})
    client.get(f"/api/conversations/{owner}")
    client.delete(f"/api/memories/{owner}")
    body = client.get("/metrics").text
    for secret in ("canaryquery", "canary.person", "example.com", str(owner)):
        assert secret not in body


def test_caddy_sends_only_the_api_to_the_api() -> None:
    """/metrics is served at the root, so this is what keeps it private."""
    conf = CADDYFILE.read_text()
    assert re.findall(r"@api path (.+)", conf) == ["/api /api/*"]
    assert conf.count("api:8000") == 1
    block = conf[conf.index("handle @api {") :]
    assert "api:8000" in block[: block.index("handle {")]


# --- database gauges ----------------------------------------------------------------------


@pytest.mark.usefixtures("clean_db")
async def test_gauges_come_from_the_database(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO ingest_runs (source, status, started_at, finished_at) VALUES "
                "('remotive', 'succeeded', now(), to_timestamp(1000)), "
                "('remotive', 'failed', now(), to_timestamp(2000))"
            )
        )
        await conn.execute(
            text(
                "INSERT INTO llm_calls (purpose, model, cost_usd, success) "
                "VALUES ('x', 'm', 0.25, true)"
            )
        )
    gauges = metrics.DbGauges(engine, 2.0)
    body = (await gauges.render()).decode()
    assert 'topfit_ingest_last_success_timestamp_seconds{source="remotive"} 1000.0' in body
    assert "topfit_llm_month_spend_usd 0.25" in body
    assert "topfit_llm_month_limit_usd 2.0" in body
    assert "topfit_db_gauges_up 1.0" in body

    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE llm_calls"))
    assert (await gauges.render()).decode() == body  # kept for DB_CACHE_S


@pytest.fixture
async def dead_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine("postgresql+psycopg://x:y@127.0.0.1:1/none")
    yield engine
    await engine.dispose()


async def test_a_dead_database_leaves_the_other_metrics(
    client: TestClient, dead_engine: AsyncEngine
) -> None:
    app = cast("FastAPI", client.app)
    app.state.db_gauges = metrics.DbGauges(dead_engine, 2.0)
    client.get("/api/healthz")
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "topfit_db_gauges_up 0.0" in r.text
    assert 'route="/api/healthz"' in r.text
    assert "topfit_jobs{" not in r.text


def test_processes_sharing_a_directory_add_up(tmp_path: Path) -> None:
    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(tmp_path)}
    count = (
        "from ranker import metrics as m; m.count_search(surface='feed', degraded=False, seconds=1)"
    )
    for _ in range(2):
        subprocess.run([sys.executable, "-c", count], cwd=BACKEND_DIR, env=env, check=True)
    out = subprocess.run(
        [sys.executable, "-c", "from ranker import metrics; print(metrics.render().decode())"],
        cwd=BACKEND_DIR,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert 'topfit_searches_total{degraded="false",surface="feed"} 2.0' in out


def test_a_metrics_error_does_not_reach_the_caller() -> None:
    metrics.count_ingest_run(source="s", status="ok", results={"fetched": -1})  # counters only rise


# --- LLM calls ----------------------------------------------------------------------------


class Reply(BaseModel):
    ok: bool


@pytest.fixture
def purpose() -> str:
    """A fresh purpose per test, so counts start at zero."""
    return f"t_{uuid.uuid4().hex[:8]}"


def _gateway(engine: AsyncEngine, provider: FakeProvider, **overrides: Any) -> LLMGateway:
    return LLMGateway(engine, get_settings().model_copy(update=overrides), provider)


async def _ask(
    gateway: LLMGateway, purpose: str, *, user_id: uuid.UUID | None = None, private: bool = False
) -> Reply:
    return await gateway.structured(
        purpose=purpose,
        tier="fast",
        schema=Reply,
        system="s",
        messages=[{"role": "user", "content": "hi"}],
        max_tokens=10,
        est_input_tokens=10,
        user_id=user_id,
        private=private,
    )


def _calls(purpose: str) -> dict[str, float]:
    return {
        outcome: _value("topfit_llm_calls_total", purpose=purpose, model=MODEL, outcome=outcome)
        for outcome in ("ok", "error", "refused")
    }


@pytest.mark.usefixtures("clean_db")
async def test_a_settled_call_counts_once(engine: AsyncEngine, purpose: str) -> None:
    await _ask(_gateway(engine, FakeProvider({"Reply": lambda _m: Reply(ok=True)})), purpose)
    assert _calls(purpose) == {"ok": 1, "error": 0, "refused": 0}
    tokens = {"purpose": purpose, "model": MODEL}
    assert _value("topfit_llm_tokens_total", **tokens, kind="input") == 100
    assert _value("topfit_llm_tokens_total", **tokens, kind="output") == 20
    async with engine.connect() as conn:
        stored = Decimal(await conn.scalar(text("SELECT sum(cost_usd) FROM llm_calls")) or 0)
    assert _value("topfit_llm_cost_usd_total", **tokens) == pytest.approx(float(stored), abs=1e-6)
    assert _value("topfit_llm_duration_seconds_count", **tokens) == 1


@pytest.mark.usefixtures("clean_db")
async def test_a_failed_call_counts_once(engine: AsyncEngine, purpose: str) -> None:
    with pytest.raises(LLMUnavailable):
        await _ask(_gateway(engine, FakeProvider({"Reply": LLMUnavailable("down")})), purpose)
    assert _calls(purpose) == {"ok": 0, "error": 1, "refused": 0}


@pytest.mark.usefixtures("clean_db")
async def test_refusals_count_and_cost_nothing(
    engine: AsyncEngine, purpose: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = FakeProvider({"Reply": lambda _m: Reply(ok=True)})
    with pytest.raises(BudgetExceeded):
        await _ask(_gateway(engine, provider, llm_monthly_budget_usd=0.0), purpose)
    assert _calls(purpose) == {"ok": 0, "error": 0, "refused": 1}

    monkeypatch.setattr(provider, "supports_agent_stream", lambda _model: False)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    with pytest.raises(LLMUnavailable):
        await _ask(_gateway(engine, provider), purpose, private=True)
    assert _calls(purpose) == {"ok": 0, "error": 0, "refused": 2}
    assert _value("topfit_llm_cost_usd_total", purpose=purpose, model=MODEL) == 0
    assert provider.calls == []


@pytest.mark.usefixtures("clean_db")
async def test_a_call_still_counts_when_its_user_is_erased(
    engine: AsyncEngine, purpose: str
) -> None:
    user_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": user_id})
    gateway = _gateway(engine, FakeProvider({}))
    row_id, worst = await gateway._reserve(  # pyright: ignore[reportPrivateUsage]
        user_id=user_id, purpose=purpose, model=MODEL, est_input_tokens=1000, max_tokens=100
    )
    assert _calls(purpose) == {"ok": 0, "error": 0, "refused": 0}  # only reserved so far
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM llm_calls"))
        await conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
    await gateway._record(  # pyright: ignore[reportPrivateUsage]
        user_id=user_id,
        purpose=purpose,
        model=MODEL,
        success=True,
        error=None,
        cost=worst,
        row_id=row_id,
        routed_model="free text from the provider",
    )
    assert _calls(purpose) == {"ok": 1, "error": 0, "refused": 0}
    assert "free text" not in metrics.render().decode()


# --- searches and imports -----------------------------------------------------------------


@pytest.mark.usefixtures("clean_db")
async def test_a_degraded_search_counts_once(engine: AsyncEngine) -> None:
    labels = {"surface": "search", "degraded": "true"}
    before = _value("topfit_searches_total", **labels)
    timed = _value("topfit_search_duration_seconds_count", surface="search")
    total = _family_total("topfit_searches_total")
    await seed_decoys(engine)
    response = await search(engine, None, None, get_settings(), SearchRequest(q="python"))
    assert response.degraded
    assert _value("topfit_searches_total", **labels) == before + 1
    assert _value("topfit_search_duration_seconds_count", surface="search") == timed + 1
    assert _family_total("topfit_searches_total") == total + 1


@respx.mock
@pytest.mark.usefixtures("clean_db")
async def test_an_import_counts_once(engine: AsyncEngine) -> None:
    payload = json.loads((BACKEND_DIR / "tests/fixtures/remotive_jobs.json").read_text())
    respx.get("https://remotive.com/api/remote-jobs").mock(
        return_value=httpx.Response(200, json=payload)
    )
    names = ("fetched", "inserted", "updated", "expired", "failed")

    def jobs() -> list[float]:
        return [_value("topfit_ingest_jobs_total", source="remotive", result=n) for n in names]

    runs, before = _family_total("topfit_ingest_runs_total"), jobs()
    done = await run_ingest(engine, get_settings(), "remotive")
    assert _family_total("topfit_ingest_runs_total") == runs + 1
    assert done.inserted > 0
    assert [a - b for a, b in zip(jobs(), before, strict=True)] == [getattr(done, n) for n in names]


# --- settings and worker ------------------------------------------------------------------


def _settings(**env: Any) -> Settings:
    return Settings(database_url="postgresql+psycopg://x:x@localhost/x", session_secret="s", **env)  # pyright: ignore[reportArgumentType]


def test_an_empty_launch_date_means_not_launched() -> None:
    assert _settings(launch_date="").launch_date is None
    assert _settings(launch_date="2027-01-05").launch_date == date(2027, 1, 5)


@pytest.fixture
def free_port() -> Iterator[int]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
    yield port


def _worker(port: int) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-m", "ranker.worker"],
        cwd=BACKEND_DIR,
        env={
            **os.environ,
            "WORKER_METRICS_PORT": str(port),
            "WORKER_HEARTBEAT_SECONDS": "0.2",
            "DATABASE_URL": "postgresql+psycopg://x:y@127.0.0.1:1/none",
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _until(proc: subprocess.Popen[str], event: str) -> str:
    assert proc.stdout is not None
    seen: list[str] = []
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and (line := proc.stdout.readline()):
        seen.append(line)
        if event in line:
            return "".join(seen)
    raise AssertionError(f"{event} not logged: {seen}")


def test_the_worker_serves_its_metrics_until_it_stops(free_port: int) -> None:
    proc = _worker(free_port)
    try:
        _until(proc, "worker_heartbeat")
        body = httpx.get(f"http://127.0.0.1:{free_port}/metrics").text
        assert "# TYPE topfit_ingest_runs_total counter" in body
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=10)
    finally:
        proc.kill()
        proc.wait()
    assert proc.returncode == 0
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", free_port))


def test_the_worker_runs_without_metrics_when_the_port_is_taken() -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        proc = _worker(taken.getsockname()[1])
        try:
            assert "worker_metrics_unavailable" in _until(proc, "worker_heartbeat")
        finally:
            proc.kill()
            proc.communicate()
