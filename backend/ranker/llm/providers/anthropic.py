"""Anthropic provider. The SDK is imported lazily so fake-provider runs never load it.

Verified against the installed SDK (anthropic 2.x): ``AsyncAnthropic(api_key, max_retries,
timeout)``, ``messages.parse(..., output_format=Model, output_config, thinking)`` returning
``parsed_output`` and ``usage.{input,output,cache_read_input,cache_creation_input}_tokens``.
The SDK uses ``httpx2``, so the timeout object is ``anthropic.Timeout``, not ``httpx.Timeout``.
No sampling parameters are ever sent.
"""

from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any

from pydantic import BaseModel, SecretStr, ValidationError

from ranker.llm.errors import LLMOutputInvalid, LLMUnavailable
from ranker.llm.providers import (
    BlockDelta,
    BlockStart,
    BlockStop,
    MessageEnd,
    MessageParam,
    ParsedResult,
    StreamEvent,
    UsageEvent,
)


class AnthropicProvider:
    def __init__(self, api_key: SecretStr | None, timeout_s: float) -> None:
        self._api_key = api_key
        self._timeout_s = timeout_s
        # Third-party boundary: the SDK client is typed Any and created on first use.
        self._client: Any = None

    def available(self) -> bool:
        return self._api_key is not None and self._api_key.get_secret_value() != ""

    def _get_client(self) -> Any:
        if self._client is None:
            import anthropic

            if self._api_key is None:
                raise LLMUnavailable("ANTHROPIC_API_KEY not set")
            self._client = anthropic.AsyncAnthropic(
                api_key=self._api_key.get_secret_value(),
                max_retries=2,
                timeout=anthropic.Timeout(self._timeout_s, connect=5.0),
            )
        return self._client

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
        if not self.available():
            raise LLMUnavailable("ANTHROPIC_API_KEY not set")
        import anthropic

        # Haiku accepts thinking disabled; Sonnet 5.5 rejects it (use between_tools).
        thinking = {"type": "disabled"} if "haiku" in model else {"type": "between_tools"}
        client = self._get_client()
        try:
            resp = await client.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,
                output_format=schema,
                output_config={"effort": "low"},
                thinking=thinking,
            )
        except anthropic.BadRequestError as exc:
            raise LLMOutputInvalid("bad request", request_rejected=True) from exc
        except (anthropic.APIConnectionError, anthropic.APIStatusError) as exc:
            raise LLMUnavailable(type(exc).__name__) from exc
        except ValidationError as exc:
            raise LLMOutputInvalid("schema validation failed") from exc
        parsed = resp.parsed_output
        if parsed is None:
            raise LLMOutputInvalid("no parsed output")
        usage = resp.usage
        return ParsedResult(
            parsed=parsed,
            input_tokens=int(usage.input_tokens),
            output_tokens=int(usage.output_tokens),
            cache_read_tokens=int(usage.cache_read_input_tokens or 0),
            cache_write_tokens=int(usage.cache_creation_input_tokens or 0),
            model=str(resp.model),
            stop_reason=resp.stop_reason,
        )

    def supports_agent_stream(self, model: str) -> bool:
        return model.startswith("claude-")

    async def stream_round(
        self,
        *,
        model: str,
        system: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        messages: list[MessageParam],
        max_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        """One streamed model round, normalised to provider-neutral events.

        Request shape: stream, between_tools thinking, medium effort, strict tools, and system
        blocks whose last static block carries cache_control. No sampling parameters.
        """
        if not self.available():
            raise LLMUnavailable("ANTHROPIC_API_KEY not set")
        import anthropic

        client = self._get_client()
        usage = [0, 0, 0, 0]  # input, output, cache read, cache write

        def snapshot() -> UsageEvent:
            return UsageEvent(usage[0], usage[1], usage[2], usage[3])

        try:
            stream = await client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=list(system),
                tools=list(tools),
                messages=messages,
                stream=True,
                thinking={"type": "between_tools"},
                output_config={"effort": "medium"},
            )
            async for ev in stream:
                kind = ev.type
                if kind == "message_start":
                    u = ev.message.usage
                    usage[0] = int(u.input_tokens or 0)
                    usage[1] = int(u.output_tokens or 0)
                    usage[2] = int(u.cache_read_input_tokens or 0)
                    usage[3] = int(u.cache_creation_input_tokens or 0)
                    yield snapshot()
                elif kind == "content_block_start":
                    yield BlockStart(ev.index, ev.content_block.model_dump())
                elif kind == "content_block_delta":
                    d = ev.delta
                    if d.type == "text_delta":
                        yield BlockDelta(ev.index, "text", d.text)
                    elif d.type == "input_json_delta":
                        yield BlockDelta(ev.index, "input_json", d.partial_json)
                    elif d.type == "thinking_delta":
                        yield BlockDelta(ev.index, "thinking", d.thinking)
                    elif d.type == "signature_delta":
                        yield BlockDelta(ev.index, "signature", d.signature)
                    else:
                        yield BlockDelta(ev.index, "other", "")
                elif kind == "content_block_stop":
                    yield BlockStop(ev.index)
                elif kind == "message_delta":
                    u = ev.usage
                    usage[1] = int(u.output_tokens or usage[1])
                    for slot, name in (
                        (0, "input_tokens"),
                        (2, "cache_read_input_tokens"),
                        (3, "cache_creation_input_tokens"),
                    ):
                        val = getattr(u, name, None)
                        if val:
                            usage[slot] = int(val)
                    yield snapshot()
                    yield MessageEnd(ev.delta.stop_reason)
        except anthropic.BadRequestError as exc:
            raise LLMOutputInvalid("bad request") from exc
        except (anthropic.APIConnectionError, anthropic.APIStatusError) as exc:
            raise LLMUnavailable(type(exc).__name__) from exc
