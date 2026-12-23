"""deploy/smoke-chat.py, offline: its parsing, its verdicts and ``--help``. No host is called."""

import importlib.util
import io
import itertools
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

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
