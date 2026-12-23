"""Shared helpers for the chat endpoint tests: a scripted provider and SSE parsing."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient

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

CHAT = "/api/chat"
ORIGIN = "http://localhost:3000"


class Replying(FakeProvider):
    """Answers every round with the same short reply."""

    async def stream_round(self, **kwargs: Any) -> AsyncIterator[StreamEvent]:
        self.requests.append(kwargs)
        for event in (
            BlockStart(0, {"type": "text", "text": ""}),
            BlockDelta(0, "text", "Hello there."),
            BlockStop(0),
            UsageEvent(100, 20, 0, 0),
            MessageEnd("end_turn"),
        ):
            yield event


def use_provider(app: Any, provider: FakeProvider) -> None:
    app.state.gateway = LLMGateway(app.state.engine, app.state.settings, provider)


def bootstrap(client: TestClient) -> dict[str, str]:
    """A new guest session; returns the headers a browser write needs."""
    response = client.post("/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"})
    assert response.status_code == 200
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}


def events(body: str) -> list[tuple[str, dict[str, Any]]]:
    """``(event, data)`` per SSE block; keep-alive comments are skipped."""
    found: list[tuple[str, dict[str, Any]]] = []
    for block in body.split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if not line.startswith(":")
        )
        if fields:
            found.append((fields["event"], json.loads(fields["data"])))
    return found


@dataclass
class Sent:
    turn_key: str
    events: list[tuple[str, dict[str, Any]]]


def send(client: TestClient, headers: dict[str, str], **body: Any) -> Sent:
    body.setdefault("turn_key", str(uuid4()))
    response = client.post(CHAT, headers=headers, json=body)
    assert response.status_code == 200, response.text
    return Sent(body["turn_key"], events(response.text))
