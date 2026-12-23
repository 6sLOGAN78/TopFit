"""deploy/smoke-chat.py, offline: its parsing, its verdicts and ``--help``. No host is called."""

import asyncio
import importlib.util
import io
import itertools
import json
import re
import socket
import subprocess
import sys
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import uvicorn
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.config_loader import load_config
from ranker.evals.agent_eval import (
    EvalDatabase,
    _seed,  # pyright: ignore[reportPrivateUsage]
    load_scenarios,
)
from ranker.ingest.normalize.dealbreakers import IndustriesConfig
from ranker.llm.client import LLMGateway
from ranker.llm.providers import (
    BlockDelta,
    BlockStart,
    BlockStop,
    MessageEnd,
    StreamEvent,
    UsageEvent,
)
from ranker.llm.providers.fake import FakeProvider
from ranker.llm.schemas import StructuredPref
from ranker.main import create_app
from ranker.services.company_tags import company_tags
from ranker.settings import get_settings

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "smoke-chat.py"


def load() -> Any:
    spec = importlib.util.spec_from_file_location("smoke_chat", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


smoke = load()


def stream(*names: str) -> list[bytes]:
    lines: list[bytes] = []
    for name in names:
        lines += [f"event: {name}\n".encode(), b'data: {"text": "REPLY-BODY"}\n', b"\n"]
    return lines


def timed(lines: list[bytes], step: float) -> Any:
    ticks = itertools.count()
    return smoke.measure(iter(lines), lambda: next(ticks) * step, deadline=1000)


def test_measure_records_first_times_and_the_terminal_event() -> None:
    lines = [b": ping\n", b"\n", *stream("tool_status", "token", "token", "jobs", "done")]
    got = timed(lines, 0.001)
    assert got.terminal == "done"
    assert got.tool_status_ms is not None and got.token_ms is not None
    assert got.tool_status_ms < got.token_ms < got.terminal_ms


@pytest.mark.parametrize(
    ("names", "step", "encoding", "problem"),
    [
        (("token", "done"), 0.1, None, None),
        (("token", "done"), 0.1, "gzip", "compressed"),
        (("token", "done"), 0.001, None, "buffered"),
        (("token",), 0.1, None, "no terminal event"),
        (("error",), 0.1, None, "error event"),
        (("done",), 0.1, None, "no token"),
    ],
)
def test_verdicts(
    names: tuple[str, ...], step: float, encoding: str | None, problem: str | None
) -> None:
    found = smoke.problems(timed(stream(*names), step), encoding)
    assert (not found) if problem is None else any(problem in f for f in found), found


def test_deadline_stops_a_stream_that_only_pings() -> None:
    ticks = itertools.count()
    pings = itertools.cycle([b": ping\n", b"\n"])
    got = smoke.measure(pings, lambda: float(next(ticks)), deadline=30)
    assert got.terminal is None


@pytest.mark.parametrize("url", ["http://example.com", "example.com", "ftp://x", "https://"])
def test_only_https_or_localhost_is_called(url: str) -> None:
    with pytest.raises(ValueError):
        smoke.origin_of(url)


def test_origin_drops_path() -> None:
    assert smoke.origin_of("https://example.com/") == "https://example.com"
    assert smoke.origin_of("http://localhost:8000") == "http://localhost:8000"


def test_output_carries_no_stream_data(capsys: pytest.CaptureFixture[str]) -> None:
    smoke.report(timed(stream("token", "done"), 0.1), 200, None, [])
    out = capsys.readouterr().out
    assert "done" in out
    assert "REPLY-BODY" not in out


def test_help_exits_zero() -> None:
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--help"], capture_output=True, timeout=30
    )
    assert result.returncode == 0


class _Reply(io.BytesIO):
    status = 200

    def __init__(self, body: bytes) -> None:
        super().__init__(body)
        self.headers: dict[str, str] = {}


def test_probe_sends_a_guest_turn_and_reports_without_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The request flow against a stand-in opener: nothing is sent anywhere."""
    sent: list[Any] = []
    replies = [_Reply(b'{"csrf_token": "tok"}'), _Reply(b"".join(stream("token", "done")))]

    class Opener:
        def open(self, request: Any, timeout: float) -> _Reply:
            sent.append(request)
            return replies.pop(0)

    monkeypatch.setattr(smoke.urllib.request, "build_opener", lambda *_: Opener())
    ticks = itertools.count()
    monkeypatch.setattr(smoke.time, "monotonic", lambda: next(ticks) * 0.1)
    assert smoke.main(["https://example.test"]) == 0
    assert [r.full_url for r in sent] == [
        "https://example.test/api/auth/guest",
        "https://example.test/api/chat",
    ]
    assert sent[0].get_header("X-guest-bootstrap") == "1"
    assert sent[1].get_header("X-csrf-token") == "tok"
    assert {r.get_header("Origin") for r in sent} == {"https://example.test"}
    assert json.loads(sent[1].data)["message"] == smoke.PROMPT
    out = capsys.readouterr().out
    assert "PASS" in out
    assert "REPLY-BODY" not in out and smoke.PROMPT not in out


# ---- the memory journey, against local servers only ----


def test_fintech_names_match_both_company_lists() -> None:
    known = {name for name, tag in company_tags().companies.items() if tag.industry == "fintech"}
    listed = load_config("industries.yaml", IndustriesConfig).companies
    known |= {c.normalized_name for c in listed if c.industry == "fintech"}
    assert set(smoke.FINTECH) == known


def test_journey_accepts_a_fintech_company_it_does_not_know(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ranking also reads each job's stored industry, so an unlisted name can sink too."""
    code, out = journey(Stub(unlisted_fintech=True), monkeypatch, capsys)
    assert code == 0, out


@pytest.mark.parametrize("extra", [["--memory-journey"], []])
def test_dry_run_makes_no_network_call(extra: list[str]) -> None:
    code = (
        "import socket, runpy, sys\n"
        "def refuse(*a, **k): raise SystemExit('network used')\n"
        "socket.socket.connect = socket.getaddrinfo = socket.create_connection = refuse\n"
        f"sys.argv = [{str(SCRIPT)!r}, 'https://example.invalid', '--dry-run', *{extra!r}]\n"
        f"runpy.run_path({str(SCRIPT)!r}, run_name='__main__')\n"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    out = result.stdout.decode()
    assert "no request was sent" in out
    assert ("delete the guest account" in out) == bool(extra)


def test_redirects_are_not_followed() -> None:
    handler = smoke.NoRedirect()
    assert handler.redirect_request(None, None, 302, "", {}, "http://elsewhere") is None


class Stub:
    """A local stand-in for the API, with switches for the ways the journey can fail."""

    def __init__(self, **faults: Any) -> None:
        self.faults = faults
        self.memories: list[dict[str, Any]] = []
        self.calls: list[tuple[str, str]] = []
        self.account_deleted = False

    def search(self) -> list[dict[str, Any]]:
        stripe = {"id": 1, "company": "Stripe, Inc."}
        other = {"id": 2, "company": "Acme"}
        if self.faults.get("no_fintech_jobs"):
            return [other]
        excluded = any(m["effects"] for m in self.memories)
        if self.faults.get("memory_changes_nothing"):
            return [stripe, other]
        if self.faults.get("unlisted_fintech"):
            sunk = {"id": 3, "company": "Unlisted Pay"}
            return [other, stripe, sunk] if excluded else [stripe, sunk, other]
        return [other, stripe] if excluded else [stripe, other]

    def preferences(self) -> dict[str, Any]:
        found = [e["value"] for m in self.memories for e in m["effects"]]
        return {"exclude_industries": found, "cities": []}

    def reply(self, method: str, path: str) -> tuple[int, bytes]:
        def ok(body: Any, status: int = 200) -> tuple[int, bytes]:
            return status, json.dumps(body).encode()

        if path == "/api/auth/guest":
            return ok({"csrf_token": "SECRET-TOKEN"})
        if path == "/api/profile":
            return ok({"preferences": self.preferences()})
        if path.startswith("/api/jobs/search"):
            return ok({"items": self.search()})
        if path == "/api/chat":
            if self.faults.get("chat_status"):
                return ok({"error": "SECRET-DETAIL"}, self.faults["chat_status"])
            if not self.memories and not self.faults.get("no_memory"):
                effect = {"field": "exclude_industries", "value": "Fintech"}
                self.memories = [{"id": 7, "content": "SECRET-MEMORY", "effects": [effect]}]
            events = [
                ("tool_status", {"tool": "search_jobs"}),
                ("token", {"text": "SECRET-REPLY"}),
                ("jobs", {"items": [{"id": 2, "company": "Acme"}]}),
                ("done", {}),
            ]
            text = "".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in events)
            return 200, text.encode()
        if path == "/api/memory":
            return ok(self.memories)
        if method == "DELETE" and path == "/api/memory/7":
            if not self.faults.get("delete_keeps_effect"):
                self.memories = []
            return 204, b""
        if method == "DELETE" and path == "/api/auth/account":
            if self.faults.get("account_delete_fails"):
                return ok({}, 503)
            self.account_deleted = True
            return 204, b""
        return ok({}, 404)


@contextmanager
def serving(stub: Stub) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            stub.calls.append((self.command, self.path))
            status, body = stub.reply(self.command, self.path)
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_DELETE = _handle

        def log_message(self, *args: Any) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def journey(
    stub: Stub, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    monkeypatch.setattr(smoke, "MEMORY_WAIT_SECONDS", 0.2)
    monkeypatch.setattr(smoke, "POLL_SECONDS", 0.05)
    with serving(stub) as origin:
        code = smoke.main([origin, "--memory-journey"])
    out = capsys.readouterr().out
    for private in ("SECRET", "Stripe", "Acme", smoke.DISLIKE, smoke.SEARCH_TURN):
        assert private not in out
    return code, out


def test_journey_passes_and_deletes_the_guest(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = Stub()
    code, out = journey(stub, monkeypatch, capsys)
    assert code == 0, out
    assert "FAIL" not in out
    assert all(f"PASS: {step} (" in out for step in smoke.JOURNEY_STEPS)
    assert stub.account_deleted
    assert stub.calls[-1] == ("DELETE", "/api/auth/account")
    assert sum(path == "/api/chat" for _, path in stub.calls) == 2


@pytest.mark.parametrize(
    "fault",
    [
        {"no_memory": True},
        {"no_fintech_jobs": True},
        {"delete_keeps_effect": True},
        {"memory_changes_nothing": True},
        {"chat_status": 429},
        {"chat_status": 500},
    ],
)
def test_a_failed_journey_still_deletes_the_guest(
    fault: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stub = Stub(**fault)
    code, out = journey(stub, monkeypatch, capsys)
    assert code == 1
    assert "FAIL: " in out
    assert stub.account_deleted


def test_a_guest_that_cannot_be_deleted_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = journey(Stub(account_delete_fails=True), monkeypatch, capsys)
    assert code == 1
    assert "FAIL: delete the guest account" in out
    assert "left behind" in out


def test_an_interrupted_journey_still_deletes_the_guest(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupt(*_: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(smoke.Session, "chat", interrupt)
    stub = Stub()
    code, _ = journey(stub, monkeypatch, capsys)
    assert code == 1
    assert stub.account_deleted


class Scripted(FakeProvider):
    """A stand-in model for the journey's two turns: one tool call, then a short reply."""

    async def stream_round(self, **kwargs: Any) -> AsyncIterator[StreamEvent]:
        messages = kwargs["messages"]
        last = messages[-1]["content"]
        if isinstance(last, str):  # the user's message: ask for a tool
            if smoke.DISLIKE in last:
                empty: dict[str, Any] = {key: [] for key in StructuredPref.model_fields}
                patch = empty | {
                    "min_salary_inr_annual": None,
                    "exclude_industries": ["fintech"],
                }
                name, args = "update_preferences", {"patch": patch}
            else:
                name, args = "search_jobs", {"query": "software engineer", "filters": None}
            call = {"type": "tool_use", "id": f"tu_{uuid4().hex}", "name": name, "input": {}}
            events: list[StreamEvent] = [
                BlockStart(0, call),
                BlockDelta(0, "input_json", json.dumps(args)),
                BlockStop(0),
                UsageEvent(100, 20, 0, 0),
                MessageEnd("tool_use"),
            ]
        else:
            found = re.search(r'<job id=\\?"(\d+)', json.dumps(last))
            said = f"Have a look: [[job:{found[1]}]]" if found else "Noted."
            events = [
                BlockStart(0, {"type": "text", "text": ""}),
                BlockDelta(0, "text", said),
                BlockStop(0),
                UsageEvent(100, 20, 0, 0),
                MessageEnd("end_turn"),
            ]
        for event in events:
            yield event


async def test_journey_against_the_real_api_with_a_stand_in_model(
    database_url: str,
    engine: AsyncEngine,
    clean_db: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The real app on localhost: paths, headers, CSRF, payload shapes and the demotion."""
    scenario = next(s for s in load_scenarios() if s.id == "no_fintech_memory_revert")
    await _seed(EvalDatabase(database_url, engine), scenario)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    for name, value in {
        "WEB_ORIGIN": origin,
        "COOKIE_SECURE": "false",
        "EMBEDDER": "fake",
        "SEARCH_PROJECTION": "false",
        "LLM_PROVIDER": "anthropic",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(smoke, "MEMORY_WAIT_SECONDS", 2.0)
    get_settings.cache_clear()
    app = create_app()
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(0.05)
        assert server.started
        app.state.gateway = LLMGateway(app.state.engine, app.state.settings, Scripted())
        code = await asyncio.to_thread(smoke.memory_journey, origin)  # signals need the main thread
    finally:
        server.should_exit = True
        await asyncio.to_thread(thread.join, 10)
        get_settings.cache_clear()
    out = capsys.readouterr().out
    assert code == 0, out
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM users WHERE is_guest")) == 1
        assert await conn.scalar(text("SELECT count(*) FROM user_memories")) == 0
