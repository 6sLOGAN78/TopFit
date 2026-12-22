"""Deterministic, network-free provider for tests and keyless runs."""

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from typing import Any, cast

from pydantic import BaseModel

from ranker.llm.providers import MessageParam, ParsedResult, StreamEvent

Responder = Callable[[list[MessageParam]], BaseModel] | Exception


class FakeProvider:
    """``responses`` maps a schema class name to a callable or an exception to raise."""

    def __init__(self, responses: Mapping[str, Responder] | None = None) -> None:
        self.responses: dict[str, Responder] = dict(responses or {})
        self.calls: list[dict[str, Any]] = []
        # Streaming: one scripted event list (or exception to raise) per round, plus the
        # requests the transport received.
        self.rounds: list[list[StreamEvent] | Exception] = []
        self.requests: list[dict[str, Any]] = []
        self.agent_stream_supported = True

    def available(self) -> bool:
        return True

    def supports_agent_stream(self, model: str) -> bool:
        return self.agent_stream_supported

    async def stream_round(
        self,
        *,
        model: str,
        system: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        messages: list[MessageParam],
        max_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        self.requests.append(
            {
                "model": model,
                "stream": True,
                "system": list(system),
                "tools": list(tools),
                "messages": messages,
                "max_tokens": max_tokens,
                "thinking": {"type": "between_tools"},
                "output_config": {"effort": "medium"},
            }
        )
        script = self.rounds.pop(0) if self.rounds else []
        if isinstance(script, Exception):
            raise script
        for event in script:
            yield event

    async def parse[T: BaseModel](
        self,
        *,
        model: str,
        schema: type[T],
        system: str,
        messages: list[MessageParam],
        max_tokens: int,
        private: bool = False,
    ) -> ParsedResult[T]:
        self.calls.append(
            {
                "model": model,
                "schema": schema,
                "system": system,
                "messages": messages,
                "max_tokens": max_tokens,
                "private": private,
            }
        )
        responder = self.responses.get(schema.__name__)
        if isinstance(responder, Exception):
            raise responder
        if responder is None:
            raise LookupError(f"FakeProvider has no response for {schema.__name__}")
        return ParsedResult(
            parsed=cast(T, responder(messages)),
            input_tokens=100,
            output_tokens=20,
            cache_read_tokens=0,
            cache_write_tokens=0,
            model=model,
            stop_reason="end_turn",
        )
