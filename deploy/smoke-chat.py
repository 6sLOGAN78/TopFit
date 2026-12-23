#!/usr/bin/env python3
"""Opt-in public probes of POST /api/chat.

    python3 deploy/smoke-chat.py https://HOST                    # is the stream incremental?
    python3 deploy/smoke-chat.py https://HOST --memory-journey   # does a chat memory work?

Add --dry-run to list the steps without making a request. Every other run costs LLM spend and
the daily chat allowance: one message for the first probe, two for the journey. Both make a
disposable guest and send fixed synthetic messages; the journey deletes its guest afterwards.
They print step names, status codes, headers and timings only, never message or reply text,
cookies, tokens, memory content or IDs. Standard library only.
"""

import argparse
import json
import re
import signal
import sys
import time
import urllib.request
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit

PROMPT = "smoke: list remote python jobs"
TIMEOUT_SECONDS = 30.0
# A first token this close to the end means the whole reply arrived in one piece.
BUFFERED_GAP_MS = 50.0

# The memory journey. A journey turn may search and take several model rounds.
DISLIKE = "I don't want fintech jobs"
SEARCH_TURN = "Find software engineer jobs for me"
TURN_SECONDS = 120.0
MEMORY_WAIT_SECONDS = 60.0
POLL_SECONDS = 2.0
# Fintech companies in backend/config/company_tags.yaml and industries.yaml. Others can be
# ranked down too: the server also knows each job's industry, which search does not return.
FINTECH = (
    "cashfree",
    "cashfree payments",
    "cleartax",
    "cred",
    "groww",
    "jupiter",
    "juspay",
    "paytm",
    "phonepe",
    "ramp",
    "razorpay",
    "razorpay software",
    "slice",
    "stripe",
    "zerodha",
    "zeta",
    "zeta suite directi",
)
# Public searches (no model call) tried until one lists a known company above another.
QUERIES = (
    "software engineer",
    "Stripe software engineer",
    "Ramp software engineer",
    "payments software engineer",
    "backend engineer",
)
PROBE_STEPS = ("guest session", "one chat turn, timed, checked for compression and buffering")
JOURNEY_STEPS = (
    "guest session",
    "read preferences before the first message",
    "find a search that lists a fintech job above another job",
    "chat A states the dislike",
    "a memory excluding fintech appears",
    "preferences show the exclusion",
    "search now lists fintech jobs lower",
    "chat B runs a search turn and returns job cards",
    "delete the memory",
    "preferences equal the first reading",
    "search order is restored",
    "delete the guest account",
)


@dataclass
class Timings:
    tool_status_ms: float | None = None
    token_ms: float | None = None
    terminal_ms: float | None = None
    terminal: str | None = None


def origin_of(url: str) -> str:
    """The origin to call. Plain HTTP is allowed only for this machine."""
    parts = urlsplit(url)
    local = parts.hostname in {"localhost", "127.0.0.1"}
    if not parts.hostname or parts.scheme not in ({"https", "http"} if local else {"https"}):
        raise ValueError("expected https://HOST")
    return f"{parts.scheme}://{parts.netloc}"


def measure(lines: Iterable[bytes], clock: Callable[[], float], deadline: float) -> Timings:
    """Read SSE lines until ``done`` or ``error``, or until ``deadline`` seconds have passed."""
    start = clock()
    found = Timings()
    for line in lines:
        elapsed = clock() - start
        if elapsed > deadline:
            break
        if not line.startswith(b"event:"):
            continue
        name = line[len(b"event:") :].strip().decode("ascii", "replace")
        if name == "tool_status" and found.tool_status_ms is None:
            found.tool_status_ms = elapsed * 1000
        elif name == "token" and found.token_ms is None:
            found.token_ms = elapsed * 1000
        elif name in {"done", "error"}:
            found.terminal, found.terminal_ms = name, elapsed * 1000
            break
    return found


def problems(found: Timings, encoding: str | None) -> list[str]:
    failed: list[str] = []
    if encoding:
        failed.append("the response is compressed")
    if found.terminal_ms is None:
        failed.append(f"no terminal event within {TIMEOUT_SECONDS:.0f} s")
        return failed
    if found.terminal == "error":
        failed.append("the turn ended in an error event")
    elif found.token_ms is None:
        failed.append("no token event")
    elif found.terminal_ms - found.token_ms < BUFFERED_GAP_MS:
        failed.append("first token arrived with the end: the stream is buffered")
    return failed


def report(found: Timings, status: int, encoding: str | None, failed: list[str]) -> None:
    def ms(value: float | None) -> str:
        return "-" if value is None else f"{value:.0f} ms"

    print(f"status: {status}")
    print(f"content-encoding: {encoding or 'none'}")
    print(f"first tool_status: {ms(found.tool_status_ms)}")
    print(f"first token: {ms(found.token_ms)}")
    print(f"terminal: {found.terminal or '-'} at {ms(found.terminal_ms)}")
    for reason in failed:
        print(f"FAIL: {reason}")
    if not failed:
        print("PASS: incremental, uncompressed stream")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could move the session and CSRF token to plain HTTP or another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_session(origin: str) -> urllib.request.OpenerDirector:
    handlers = [urllib.request.HTTPCookieProcessor(CookieJar()), NoRedirect()]
    if urlsplit(origin).hostname in {"localhost", "127.0.0.1"}:
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def probe(origin: str) -> int:
    opener = open_session(origin)

    def post(path: str, body: bytes, headers: dict[str, str]):
        request = urllib.request.Request(  # noqa: S310 - scheme checked by origin_of
            origin + path,
            data=body,
            method="POST",
            headers={"Origin": origin, "Accept-Encoding": "gzip, zstd", **headers},
        )
        return opener.open(request, timeout=TIMEOUT_SECONDS)

    try:
        with post("/api/auth/guest", b"", {"X-Guest-Bootstrap": "1"}) as response:
            # The session reply is small JSON; the proxy sends /api uncompressed.
            token = json.load(response)["csrf_token"]
        body = json.dumps({"message": PROMPT, "turn_key": str(uuid.uuid4())}).encode()
        headers = {"Content-Type": "application/json", "X-CSRF-Token": token}
        with post("/api/chat", body, headers) as response:
            encoding = response.headers.get("Content-Encoding")
            if encoding:  # compressed lines cannot be read, and that already fails the probe
                found = Timings()
            else:
                found = measure(iter(response.readline, b""), time.monotonic, TIMEOUT_SECONDS)
            failed = problems(found, encoding)
            report(found, response.status, encoding, failed)
    except HTTPError as exc:
        print(f"FAIL: HTTP {exc.code}")
        return 1
    except (URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
        print(f"FAIL: {type(exc).__name__}")
        return 1
    return 1 if failed else 0


class StepFailed(Exception):
    """A journey check did not hold. The message is written here and carries no data."""


def is_fintech(company: str | None) -> bool:
    words = re.sub(r"[^a-z0-9]+", " ", (company or "").casefold()).split()
    while words and words[-1] in {"inc", "llc", "ltd", "limited"}:
        words.pop()
    return " ".join(words) in FINTECH


def fintech_above_other(items: list[dict]) -> bool:
    flags = [is_fintech(item.get("company")) for item in items]
    return any(flag and not all(flags[i + 1 :]) for i, flag in enumerate(flags))


def first_fintech(items: list[dict]) -> int:
    """Position of the best placed known fintech job; past the end when there is none."""
    return next((i for i, x in enumerate(items) if is_fintech(x.get("company"))), len(items))


def fintech_ids(items: list[dict]) -> set:
    return {item["id"] for item in items if is_fintech(item.get("company"))}


def excludes_fintech(memory: dict) -> bool:
    return any(
        effect["field"] == "exclude_industries" and str(effect["value"]).casefold() == "fintech"
        for effect in memory["effects"]
    )


def excluded(preferences: dict) -> bool:
    return "fintech" in {str(v).casefold() for v in preferences["exclude_industries"]}


class Session:
    """One disposable guest. It sends what the web app sends: Origin, cookies, CSRF token."""

    def __init__(self, origin: str) -> None:
        self.origin = origin
        self.opener = open_session(origin)
        self.token: str | None = None
        self.asked_for_guest = False

    def open(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ):
        sent = {"Origin": self.origin, **(headers or {})}
        if self.token:
            sent["X-CSRF-Token"] = self.token
        data = None if method == "GET" else b""
        if body is not None:
            data = json.dumps(body).encode()
            sent["Content-Type"] = "application/json"
        request = urllib.request.Request(  # noqa: S310 - scheme checked by origin_of
            self.origin + path, data=data, method=method, headers=sent
        )
        return self.opener.open(request, timeout=timeout)

    def read(self, method: str, path: str, **kwargs):
        with self.open(method, path, **kwargs) as response:
            raw = response.read()
        return json.loads(raw) if raw else None

    def start(self) -> None:
        self.asked_for_guest = True
        reply = self.read("POST", "/api/auth/guest", headers={"X-Guest-Bootstrap": "1"})
        self.token = reply["csrf_token"]

    def preferences(self) -> dict:
        return self.read("GET", "/api/profile")["preferences"]

    def search(self, query: str) -> list[dict]:
        # auto=false: rules only, so this never calls a model.
        params = urlencode({"q": query, "auto": "false"})
        return self.read("GET", f"/api/jobs/search?{params}")["items"]

    def memories(self) -> list[dict]:
        return self.read("GET", "/api/memory")

    def forget(self, memory: dict) -> None:
        self.read("DELETE", f"/api/memory/{int(memory['id'])}")

    def chat(self, message: str) -> tuple[set[str], int]:
        """One turn in a new conversation: the tools that ran and the number of job cards."""
        body = {"message": message, "turn_key": str(uuid.uuid4())}
        tools: set[str] = set()
        cards = 0
        name = ""
        deadline = time.monotonic() + TURN_SECONDS
        with self.open("POST", "/api/chat", body=body, timeout=TIMEOUT_SECONDS) as response:
            for line in iter(response.readline, b""):
                if time.monotonic() > deadline:
                    break
                if line.startswith(b"event:"):
                    name = line[len(b"event:") :].strip().decode("ascii", "replace")
                    if name == "done":
                        return tools, cards
                    if name == "error":
                        raise StepFailed("the turn ended in an error event")
                elif line.startswith(b"data:") and name in {"tool_status", "jobs"}:
                    data = json.loads(line[len(b"data:") :])
                    if name == "jobs":
                        cards = len(data["items"])
                    else:
                        tools.add(data["tool"])
        raise StepFailed("the turn did not finish")

    def close(self) -> None:
        """Delete the guest and everything it owns. Safe when no guest was ever made."""
        if self.token is None:
            try:  # the reply to the bootstrap may have been lost after the guest was made
                self.token = self.read("GET", "/api/auth/me")["csrf_token"]
            except HTTPError as exc:
                exc.close()
                if exc.code == 401:
                    return
                raise
        self.read("DELETE", "/api/auth/account", body={"confirm": "DELETE"})


def _step(name: str, work: Callable[[], object]):
    started = time.monotonic()

    def took() -> str:
        return f"({(time.monotonic() - started) * 1000:.0f} ms)"

    try:
        result = work()
    except BaseException as exc:
        if isinstance(exc, StepFailed):
            why = str(exc)
        elif isinstance(exc, HTTPError):
            why = f"HTTP {exc.code}"
            exc.close()
        else:
            why = type(exc).__name__  # never the message: it can quote a reply
        print(f"FAIL: {name}: {why} {took()}", flush=True)
        raise
    print(f"PASS: {name} {took()}", flush=True)
    return result


def _check(condition: bool, why: str) -> None:
    if not condition:
        raise StepFailed(why)


def _run_journey(session: Session) -> None:
    names = iter(JOURNEY_STEPS)

    def step(work: Callable[[], object]):
        return _step(next(names), work)

    step(session.start)
    before = step(session.preferences)

    def baseline() -> tuple[str, set, int]:
        _check(not excluded(before), "a new guest already excludes fintech")
        for query in QUERIES:
            items = session.search(query)
            if fintech_above_other(items):
                return query, fintech_ids(items), first_fintech(items)
        raise StepFailed("no search lists a known fintech job above another: cannot check")

    query, known, first = step(baseline)
    step(lambda: session.chat(DISLIKE))

    def remembered() -> None:
        deadline = time.monotonic() + MEMORY_WAIT_SECONDS
        while not any(excludes_fintech(m) for m in session.memories()):
            _check(time.monotonic() < deadline, "no such memory in time")
            time.sleep(POLL_SECONDS)

    step(remembered)
    step(lambda: _check(excluded(session.preferences()), "preferences do not show it"))

    def demoted() -> None:
        items = session.search(query)
        _check(bool(items), "the search returned nothing")
        _check(first_fintech(items) > first, "the best placed fintech job did not move down")

    step(demoted)

    def second_chat() -> None:
        tools, cards = session.chat(SEARCH_TURN)
        _check("search_jobs" in tools, "no search ran")
        _check(cards > 0, "no job cards")

    step(second_chat)

    def delete() -> None:
        for memory in session.memories():
            if excludes_fintech(memory):
                session.forget(memory)
        _check(not excluded(session.preferences()), "the exclusion is still there")

    step(delete)

    def restored_preferences() -> None:
        for memory in session.memories():  # anything else the two turns remembered
            session.forget(memory)
        _check(session.preferences() == before, "preferences differ from the first reading")

    step(restored_preferences)

    def restored_order() -> None:
        items = session.search(query)
        _check(
            (fintech_ids(items), first_fintech(items)) == (known, first),
            "the fintech jobs did not return to their places",
        )

    step(restored_order)


def memory_journey(origin: str) -> int:
    session = Session(origin)
    passed = False
    try:
        _run_journey(session)
        passed = True
    except KeyboardInterrupt:
        print("FAIL: interrupted")
    except Exception:  # already reported by the step that raised it
        passed = False
    finally:
        if session.asked_for_guest:
            try:
                _step(JOURNEY_STEPS[-1], session.close)
            except BaseException:
                passed = False
                print("FAIL: the disposable guest was left behind on the server")
    print("PASS: memory journey" if passed else "FAIL: memory journey")
    return 0 if passed else 1


def _interrupt(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Probe the public chat stream (costs LLM spend).")
    parser.add_argument("url", help="https://HOST")
    parser.add_argument(
        "--memory-journey",
        action="store_true",
        help="check that a memory made in chat changes results and can be deleted",
    )
    parser.add_argument("--dry-run", action="store_true", help="list the steps, send nothing")
    args = parser.parse_args(argv)
    try:
        origin = origin_of(args.url)
    except ValueError as exc:
        parser.error(str(exc))
    if args.dry_run:
        steps = JOURNEY_STEPS if args.memory_journey else PROBE_STEPS
        for number, name in enumerate(steps, 1):
            print(f"{number}. {name}")
        print("dry run: no request was sent")
        return 0
    if not args.memory_journey:
        return probe(origin)
    # A closed terminal or a `kill` must still reach the cleanup.
    previous = {s: signal.signal(s, _interrupt) for s in (signal.SIGTERM, signal.SIGHUP)}
    try:
        return memory_journey(origin)
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


if __name__ == "__main__":
    sys.exit(main())
