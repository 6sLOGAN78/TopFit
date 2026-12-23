#!/usr/bin/env python3
"""Opt-in public probe of POST /api/chat: is the stream incremental and uncompressed?

    python3 deploy/smoke-chat.py https://HOST

Every run costs LLM spend and one message of this address's daily allowance. It makes a
disposable guest, sends one fixed synthetic message and prints status codes, headers and
timings only, never message or reply text. Standard library only.
"""

import argparse
import json
import sys
import time
import urllib.request
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

PROMPT = "smoke: list remote python jobs"
TIMEOUT_SECONDS = 30.0
# A first token this close to the end means the whole reply arrived in one piece.
BUFFERED_GAP_MS = 50.0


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


def probe(origin: str) -> int:
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Probe the public chat stream (costs LLM spend).")
    parser.add_argument("url", help="https://HOST")
    args = parser.parse_args(argv)
    try:
        origin = origin_of(args.url)
    except ValueError as exc:
        parser.error(str(exc))
    return probe(origin)


if __name__ == "__main__":
    sys.exit(main())
