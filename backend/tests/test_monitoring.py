"""OPS-05: Sentry is inert without a DSN and scrubs everything but an allow-list."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import sentry_sdk
from fastapi import APIRouter, FastAPI, Request
from fastapi.testclient import TestClient
from sentry_sdk.transport import Transport

from ranker.observability import init_sentry, scrub_event
from ranker.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
CANARIES = [f"CANARY{i}" for i in range(1, 8)]


class CapturingTransport(Transport):
    def __init__(self, options: dict[str, Any]) -> None:
        super().__init__(options)
        self.events: list[dict[str, Any]] = []

    def capture_envelope(self, envelope: Any) -> None:
        for item in envelope.items:
            if item.headers.get("type") == "event":
                self.events.append(item.payload.json)


def _settings(dsn: str | None) -> Settings:
    return Settings(  # pyright: ignore[reportCallIssue]
        database_url="postgresql+psycopg://x:x@localhost/x",
        session_secret="s",  # pyright: ignore[reportArgumentType]
        sentry_dsn=dsn,  # pyright: ignore[reportArgumentType]
        sentry_environment="test",
        sentry_release="rel-1",
    )


@pytest.fixture
def transport() -> Iterator[CapturingTransport]:
    t = CapturingTransport({})
    assert init_sentry(_settings("https://key@o0.ingest.sentry.io/1"), "api", transport=t)
    yield t
    sentry_sdk.get_client().close()
    sentry_sdk.init()  # reset to the inert client


def test_inert_without_dsn() -> None:
    assert init_sentry(_settings(None), "api") is False
    assert sentry_sdk.get_client().is_active() is False
    assert init_sentry(_settings(""), "worker") is False


def _app() -> FastAPI:
    router = APIRouter()

    @router.post("/api/chat")
    async def chat(request: Request) -> None:
        await request.json()
        raise RuntimeError("boom")

    app = FastAPI()
    app.include_router(router)
    return app


def test_api_event_is_scrubbed(transport: CapturingTransport) -> None:
    client = TestClient(_app(), raise_server_exceptions=False)
    client.cookies.set("rk_session", "CANARY1")
    r = client.post(
        "/api/chat?q=CANARY4",
        json={"resume": "CANARY5", "message": "CANARY6"},
        headers={"Authorization": "Bearer CANARY2", "X-CSRF-Token": "CANARY3"},
    )
    assert r.status_code == 500
    sentry_sdk.flush()
    assert transport.events
    event = transport.events[0]
    blob = json.dumps(event)
    for canary in CANARIES:
        assert canary not in blob
    assert event["exception"]["values"][0]["type"] == "RuntimeError"
    assert event["transaction"] == "/api/chat"
    assert event["environment"] == "test"
    assert event["release"] == "rel-1"
    assert event["tags"]["component"] == "api"
    assert not event.get("breadcrumbs")
    assert "user" not in event
    assert event["request"] == {"url": event["request"]["url"], "method": "POST"}
    assert "?" not in event["request"]["url"]


def test_worker_event_is_scrubbed(transport: CapturingTransport) -> None:
    def handler() -> None:
        payload = {"resume_text": "CANARY7"}  # noqa: F841 - a local that must not leak
        raise ValueError("handler failed")

    try:
        handler()
    except ValueError as exc:
        sentry_sdk.capture_exception(exc)
    sentry_sdk.flush()
    blob = json.dumps(transport.events[0])
    assert "CANARY7" not in blob
    assert "vars" not in blob
    frames = transport.events[0]["exception"]["values"][0]["stacktrace"]["frames"]
    assert all(set(f) <= {"filename", "function", "lineno"} for f in frames)


def test_scrub_event_allow_list_and_message_limit() -> None:
    event = {
        "message": "CANARY",
        "user": {"email": "a@b.co"},
        "extra": {"x": 1},
        "contexts": {"c": 1},
        "environment": "production",
        "exception": {
            "values": [
                {
                    "type": "KeyError",
                    "value": "mail a@b.co " + "x" * 500,
                    "stacktrace": {
                        "frames": [
                            {"filename": "a.py", "function": "f", "lineno": 3, "vars": {"k": 1}}
                        ]
                    },
                }
            ]
        },
    }
    out = scrub_event(event, {})  # pyright: ignore[reportArgumentType]
    assert out is not None
    assert set(out) <= {"environment", "release", "transaction", "tags", "exception", "request"}
    value = out["exception"]["values"][0]
    assert len(value["value"]) <= 200
    assert "a@b.co" not in value["value"]
    assert value["stacktrace"]["frames"] == [{"filename": "a.py", "function": "f", "lineno": 3}]


def test_healthz_survives_llm_down_and_budget_exhausted(
    make_client: Any, database_url: str
) -> None:
    client = make_client(
        {"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "", "LLM_MONTHLY_BUDGET_USD": "0"}
    )
    assert client.get("/api/healthz").status_code == 200


def test_monitoring_runbook_and_env() -> None:
    doc = (ROOT / "docs/operations/monitoring.md").read_text()
    assert "/api/healthz" in doc
    assert "5 minutes" in doc
    assert doc.count("pending (owner, 05-12 checkpoint)") == 4
    for row in ("API/worker DSN", "Web DSN", "Uptime monitor", "Alert contact"):
        assert row in doc
    env = (ROOT / ".env.example").read_text()
    assert "\nSENTRY_DSN=\n" in env
    assert "\nNEXT_PUBLIC_SENTRY_DSN=\n" in env
