"""POST /api/chat as native SSE: events, errors, delivery and disconnects (AGENT-02/08)."""

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import fastapi.routing
import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.datastructures import State
from starlette.requests import Request
from starlette.responses import Response

from ranker.agent.tools import ToolExecutor
from ranker.api.chat import ChatRequest, _admit  # pyright: ignore[reportPrivateUsage]
from ranker.api.chat import chat as chat_endpoint
from ranker.llm.client import LLMGateway
from ranker.llm.errors import LLMUnavailable
from ranker.llm.providers import (
    BlockDelta,
    BlockStart,
    BlockStop,
    MessageEnd,
    StreamEvent,
    UsageEvent,
)
from ranker.llm.providers.fake import FakeProvider
from ranker.main import create_app
from ranker.settings import get_settings
from tests.chat_support import CHAT, ORIGIN, Replying, bootstrap, events, send, use_provider

Make = Callable[[dict[str, str]], TestClient]
USAGE = UsageEvent(100, 20, 0, 0)
TERMINAL = {"done", "error"}


@pytest.fixture
def db(database_url: str) -> Iterator[Engine]:
    engine = create_engine(database_url)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE users, llm_calls, rate_limit_counters, tasks CASCADE"))
    yield engine
    engine.dispose()


def scalar(db: Engine, sql: str) -> Any:
    with db.connect() as conn:
        return conn.scalar(text(sql))


def says(*chunks: str) -> list[StreamEvent]:
    return [
        BlockStart(0, {"type": "text", "text": ""}),
        *[BlockDelta(0, "text", c) for c in chunks],
        BlockStop(0),
        USAGE,
        MessageEnd("end_turn"),
    ]


def searches() -> list[StreamEvent]:
    block = {"type": "tool_use", "id": "tu_1", "name": "search_jobs", "input": {}}
    args = json.dumps({"query": "python", "filters": None, "limit": None})
    return [
        BlockStart(0, block),
        BlockDelta(0, "input_json", args),
        BlockStop(0),
        USAGE,
        MessageEnd("tool_use"),
    ]


class Gated(FakeProvider):
    """Streams one delta, then waits for ``release`` before finishing."""

    def __init__(self) -> None:
        super().__init__()
        self.release = threading.Event()
        self.closed = threading.Event()

    async def stream_round(self, **kwargs: Any) -> AsyncIterator[StreamEvent]:
        self.requests.append(kwargs)
        try:
            yield BlockStart(0, {"type": "text", "text": ""})
            yield BlockDelta(0, "text", "Looking ")
            while not self.release.is_set():  # noqa: ASYNC110 - set from another thread
                await asyncio.sleep(0.01)
            yield BlockDelta(0, "text", "done.")
            yield BlockStop(0)
            yield USAGE
            yield MessageEnd("end_turn")
        finally:
            self.closed.set()


class Flood(Gated):
    """Streams faster than any client reads."""

    async def stream_round(self, **kwargs: Any) -> AsyncIterator[StreamEvent]:
        self.requests.append(kwargs)
        try:
            yield BlockStart(0, {"type": "text", "text": ""})
            while True:
                yield BlockDelta(0, "text", "x" * 20_000)
                await asyncio.sleep(0.001)
        finally:
            self.closed.set()


# ---- events and errors ----


@pytest.mark.usefixtures("clean_db")
def test_events_and_done_payload(client: TestClient, db: Engine) -> None:
    provider = FakeProvider()
    provider.rounds = [searches(), says("Here you go.")]
    use_provider(client.app, provider)
    headers = bootstrap(client)
    body = {"message": "python jobs", "turn_key": str(uuid4())}
    response = client.post(CHAT, headers=headers, json=body)
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "content-encoding" not in response.headers
    assert "no-store" in response.headers["cache-control"]
    assert response.headers["x-accel-buffering"] == "no"
    got = events(response.text)
    names = [name for name, _ in got]
    assert names[:2] == ["tool_status", "tool_status"]
    assert set(names[2:-1]) == {"token"}
    assert names[-1] == "done"
    assert got[0][1] == {"tool": "search_jobs", "state": "running", "label": got[0][1]["label"]}
    done = got[-1][1]
    assert set(done) == {"conversation_id", "message_id", "degraded"}
    assert done["conversation_id"] == str(scalar(db, "SELECT id FROM conversations"))


def test_follow_up_stays_in_the_conversation(client: TestClient, db: Engine) -> None:
    use_provider(client.app, Replying())
    headers = bootstrap(client)
    first = send(client, headers, message="hi")
    cid = first.events[-1][1]["conversation_id"]
    second = send(client, headers, message="more", conversation_id=cid)
    assert second.events[-1][1]["conversation_id"] == cid
    assert scalar(db, "SELECT count(*) FROM conversations") == 1


@pytest.mark.parametrize("fault", ["unavailable", "budget", "no_gateway"])
def test_llm_faults_end_in_one_llm_unavailable_error(
    make_client: Make, db: Engine, fault: str
) -> None:
    client = make_client({"LLM_MONTHLY_BUDGET_USD": "0"} if fault == "budget" else {})
    provider = FakeProvider()
    provider.rounds = [LLMUnavailable("secret provider detail")]
    use_provider(client.app, provider)
    if fault == "no_gateway":
        assert isinstance(client.app, FastAPI)
        client.app.state.gateway = None
    got = send(client, bootstrap(client), message="hi").events
    assert [n for n, _ in got if n in TERMINAL] == ["error"]
    assert got[-1][0] == "error"
    assert got[-1][1]["code"] == "llm_unavailable"
    assert "secret" not in json.dumps(got)


def test_unexpected_stream_failure_still_ends_in_error(
    client: TestClient, db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(**_: Any) -> AsyncIterator[Any]:
        raise RuntimeError("private detail")
        yield

    monkeypatch.setattr("ranker.api.chat.run_turn", broken)
    got = send(client, bootstrap(client), message="hi").events
    assert got == [("error", {"code": "internal", "message": got[0][1]["message"]})]
    assert "private" not in got[0][1]["message"]


def test_openapi_has_the_payload_models() -> None:
    schema = create_app().openapi()
    components = schema["components"]["schemas"]
    names = ("Token", "ToolStatus", "Jobs", "Done", "Error")
    for name in (*(f"{n}Payload" for n in names), "ChatRequest", "JobResult"):
        assert name in components
    assert components["ChatRequest"]["properties"]["message"]["maxLength"] == 2000
    op = schema["paths"]["/api/chat"]["post"]
    assert "text/event-stream" in op["responses"]["200"]["content"]
    for status in ("403", "404", "409", "422", "429"):
        ref = op["responses"][status]["content"]["application/json"]["schema"]
        assert ref == {"$ref": "#/components/schemas/ErrorResponse"}


async def test_a_turn_left_paused_between_events_is_stored(engine: AsyncEngine, db: Engine) -> None:
    """A disconnect can find the endpoint parked at ``yield``, where no cancellation reaches
    it. The dependency's teardown must close the turn, not leave it to the garbage collector."""
    provider = Gated()
    owner = scalar(db, "SELECT gen_random_uuid()")
    with db.begin() as conn:
        conn.execute(text("INSERT INTO users(id) VALUES (:id)"), {"id": owner})

    class App:
        state = State()

    App.state.engine = engine
    App.state.settings = get_settings()
    App.state.gateway = LLMGateway(engine, get_settings(), provider)
    request = Request({"type": "http", "app": App, "headers": [], "client": ("10.0.0.1", 1)})
    body = ChatRequest(message="hi", turn_key=uuid4())
    scope = asynccontextmanager(_admit)(request, Response(), body, owner)
    async with scope as admitted:
        stream = chat_endpoint(request, admitted)
        first = await anext(stream)
        assert first.event == "token"  # pyright: ignore[reportAttributeAccessIssue]
        assert not stored(db)
    for _ in range(100):
        if stored(db):
            break
        await asyncio.sleep(0.02)
    assert stored(db)
    assert scalar(db, "SELECT content FROM messages WHERE role='assistant'") == "Looking "
    await stream.aclose()  # pyright: ignore[reportAttributeAccessIssue]


# ---- over a real connection ----


@dataclass
class Live:
    http: httpx.Client
    headers: dict[str, str]
    app: Any

    def chat(self, **body: Any) -> Any:
        body = {"message": "hi", "turn_key": str(uuid4()), **body}
        return self.http.stream("POST", CHAT, headers=self.headers, json=body)


@contextmanager
def serve(provider: FakeProvider) -> Iterator[Live]:
    get_settings.cache_clear()
    app = create_app()
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        until(lambda: server.started)
        port = server.servers[0].sockets[0].getsockname()[1]
        use_provider(app, provider)
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=20) as http:
            r = http.post("/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"})
            headers = {"Origin": ORIGIN, "X-CSRF-Token": r.json()["csrf_token"]}
            yield Live(http, headers, app)
    finally:
        if isinstance(provider, Gated):
            provider.release.set()
        server.should_exit = True
        thread.join(15)
        get_settings.cache_clear()


def until(check: Callable[[], Any], seconds: float = 10) -> None:
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


@pytest.fixture
def live_env(database_url: str, db: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COOKIE_SECURE", "false")  # the test server speaks plain HTTP
    monkeypatch.setenv("SEARCH_PROJECTION", "false")  # no background connection use


def lines_until(lines: Iterator[str], wanted: str) -> list[str]:
    seen: list[str] = []
    for line in lines:
        seen.append(line)
        if line == wanted:
            return seen
    raise AssertionError(f"stream ended without {wanted!r}: {seen}")


def stored(db: Engine) -> bool:
    """The lease is released in the same transaction that stores the reply."""
    lease = """SELECT count(*) FROM messages WHERE tool_calls @> '[{"type":"lease"}]'"""
    return (
        scalar(db, lease) == 0
        and scalar(db, "SELECT count(*) FROM llm_calls WHERE error='pending'") == 0
    )


@pytest.mark.usefixtures("live_env")
def test_first_token_before_delayed_done_over_http() -> None:
    provider = Gated()
    with serve(provider) as live, live.chat() as response:
        assert "content-encoding" not in response.headers
        assert response.headers["content-type"].startswith("text/event-stream")
        lines = response.iter_lines()
        lines_until(lines, "event: token")
        first = time.monotonic()
        threading.Timer(1.5, provider.release.set).start()
        lines_until(lines, "event: done")
        assert time.monotonic() - first >= 1.0


@pytest.mark.usefixtures("live_env")
def test_no_database_connection_is_held_while_the_response_streams() -> None:
    provider = Gated()
    with serve(provider) as live, live.chat() as response:
        lines = response.iter_lines()
        lines_until(lines, "event: token")
        pool = live.app.state.engine.pool
        until(lambda: pool.checkedout() == 0, seconds=2)
        provider.release.set()
        lines_until(lines, "event: done")


@pytest.mark.usefixtures("live_env")
def test_ping_while_the_model_is_slow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fastapi.routing, "_PING_INTERVAL", 0.1)
    provider = Gated()
    with serve(provider) as live, live.chat() as response:
        lines = response.iter_lines()
        lines_until(lines, "event: token")
        lines_until(lines, ": ping")
        lines_until(lines, ": ping")
        assert not provider.closed.is_set()
        provider.release.set()
        rest = lines_until(lines, "event: done")
        assert any("done." in line for line in rest)


@pytest.mark.usefixtures("live_env")
def test_ping_while_a_tool_is_slow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fastapi.routing, "_PING_INTERVAL", 0.1)
    real = ToolExecutor.execute

    async def slow(self: ToolExecutor, call: Any) -> Any:
        await asyncio.sleep(0.6)
        return await real(self, call)

    monkeypatch.setattr(ToolExecutor, "execute", slow)
    provider = FakeProvider()
    provider.rounds = [searches(), says("Found some.")]
    with serve(provider) as live, live.chat() as response:
        lines = response.iter_lines()
        lines_until(lines, "event: tool_status")
        lines_until(lines, ": ping")
        lines_until(lines, "event: done")


@pytest.mark.usefixtures("live_env")
@pytest.mark.parametrize("kind", [Gated, Flood])
def test_disconnect_cancels_stores_once_and_retry_repeats_nothing(
    db: Engine, kind: type[Gated]
) -> None:
    provider = kind()
    key = str(uuid4())
    with serve(provider) as live:
        with live.chat(turn_key=key) as response:
            lines_until(response.iter_lines(), "event: token")
            if kind is Flood:
                time.sleep(0.5)  # let the server back up behind the unread stream
        assert provider.closed.wait(10)
        until(lambda: stored(db))
        assert scalar(db, "SELECT status FROM messages WHERE role='assistant'") == "interrupted"
        assert scalar(db, "SELECT content FROM messages WHERE role='assistant'") != ""
        with live.chat(turn_key=key) as again:
            got = events(again.read().decode())
        assert [n for n, _ in got] == ["token", "error"]
        assert got[-1][1]["code"] == "internal"
    assert len(provider.requests) == 1
    assert scalar(db, "SELECT count(*) FROM messages WHERE role='user'") == 1
    assert scalar(db, "SELECT count(*) FROM llm_calls") == 1


@pytest.mark.usefixtures("live_env")
def test_busy_conversation_and_running_turn_key(db: Engine) -> None:
    provider = Gated()
    key = str(uuid4())
    with serve(provider) as live, live.chat(turn_key=key) as first:
        lines = first.iter_lines()
        lines_until(lines, "event: token")
        cid = str(scalar(db, "SELECT id FROM conversations"))
        for body in ({"turn_key": key}, {"conversation_id": cid}):
            with live.chat(**body) as other:
                got = events(other.read().decode())
            assert [(n, d["code"]) for n, d in got] == [("error", "rate_limited")]
        assert scalar(db, "SELECT count(*) FROM messages WHERE role='user'") == 1
        provider.release.set()
        lines_until(lines, "event: done")
    assert len(provider.requests) == 1
