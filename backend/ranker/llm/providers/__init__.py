"""Provider interface for the LLM gateway."""

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol, TypedDict

from pydantic import BaseModel


class MessageParam(TypedDict):
    """A chat message. ``content`` keeps provider content blocks as-is (thinking with its
    signature, tool_use, tool_result, ...): never flatten them to strings.
    """

    role: Literal["user", "assistant"]
    content: str | list[Any]


@dataclass
class ParsedResult[T: BaseModel]:
    parsed: T
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    model: str
    stop_reason: str | None
    # Provider-reported USD cost (OpenRouter ``usage.cost``); None when not reported.
    cost_usd: Decimal | None = None


@dataclass(frozen=True)
class BlockStart:
    """A content block opened; ``block`` is the provider's start payload (type, id, name...)."""

    index: int
    block: Mapping[str, Any]


@dataclass(frozen=True)
class BlockDelta:
    """``kind`` is text, input_json, thinking, signature or other."""

    index: int
    kind: Literal["text", "input_json", "thinking", "signature", "other"]
    value: str


@dataclass(frozen=True)
class BlockStop:
    index: int


@dataclass(frozen=True)
class UsageEvent:
    """Cumulative usage seen so far in this round."""

    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    # Provider-reported USD cost for the round (OpenRouter ``usage.cost``); None when absent.
    cost_usd: Decimal | None = None


@dataclass(frozen=True)
class MessageEnd:
    stop_reason: str | None


StreamEvent = BlockStart | BlockDelta | BlockStop | UsageEvent | MessageEnd


class Provider(Protocol):
    def available(self) -> bool: ...

    def supports_agent_stream(self, model: str) -> bool: ...

    def stream_round(
        self,
        *,
        model: str,
        system: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        messages: list[MessageParam],
        max_tokens: int,
    ) -> AsyncIterator[StreamEvent]: ...

    async def parse[T: BaseModel](
        self,
        *,
        model: str,
        schema: type[T],
        system: str,
        messages: list[MessageParam],
        max_tokens: int,
        private: bool = False,
    ) -> ParsedResult[T]: ...
