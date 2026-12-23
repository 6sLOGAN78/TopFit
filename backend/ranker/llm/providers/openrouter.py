"""OpenRouter provider: OpenAI-compatible chat completions with strict JSON-schema output.

Used to run enrichment on free models until an Anthropic key exists. The API key is only
ever placed in the Authorization header; prompts, responses and the key are never logged.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Mapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any, cast

import httpx
import structlog
from pydantic import BaseModel, SecretStr, ValidationError

from ranker.llm.errors import LLMAuthError, LLMOutputInvalid, LLMUnavailable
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

log = structlog.get_logger("ranker.llm.openrouter")

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
_MAX_RETRIES = 2
_RETRY_AFTER_CAP_S = 10.0
_BACKOFF_S = 1.0
_APP_HEADERS = {"HTTP-Referer": "https://topfit.duckdns.org", "X-Title": "Ranker"}


def _flatten(content: str | list[Any]) -> str:
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":  # pyright: ignore[reportUnknownMemberType]
            parts.append(str(block.get("text", "")))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    return "\n".join(parts)


def _retry_delay(resp: httpx.Response | None, attempt: int) -> float:
    if resp is not None:
        raw = resp.headers.get("retry-after")
        if raw is not None:
            try:
                return min(max(float(raw), 0.0), _RETRY_AFTER_CAP_S)
            except ValueError:
                pass
    return min(_BACKOFF_S * (2**attempt), _RETRY_AFTER_CAP_S)


def _int_or_none(value: Any) -> int | None:
    try:
        return None if value is None else int(value)
    except TypeError, ValueError:
        return None


def _usage_of(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        return {}
    raw: Any = cast(dict[str, Any], body).get("usage")
    return cast(dict[str, Any], raw) if isinstance(raw, dict) else {}


def _cost_of(usage: dict[str, Any]) -> Decimal | None:
    """OpenRouter's own USD cost for the call, or None when missing or not a sane number."""
    raw_cost = usage.get("cost")
    if raw_cost is None or isinstance(raw_cost, bool):
        return None
    try:
        cost = Decimal(str(raw_cost))
    except InvalidOperation:
        return None
    return cost if cost.is_finite() and cost >= 0 else None


def _billed_usage(usage: dict[str, Any]) -> dict[str, Any]:
    """Usage from a reply whose content was unusable; failed calls are still billed."""
    if not usage:
        return {}
    details = usage.get("prompt_tokens_details")
    cached = _int_or_none(details.get("cached_tokens")) if isinstance(details, dict) else None  # pyright: ignore[reportUnknownMemberType]
    cost = _cost_of(usage)
    return {
        "input_tokens": _int_or_none(usage.get("prompt_tokens")),
        "output_tokens": _int_or_none(usage.get("completion_tokens")),
        "cache_read_tokens": cached,
        "cost_usd": cost,
    }


def _raise_stream_error(err: Any) -> None:
    """Map an in-stream ``error`` event to the gateway errors."""
    info: dict[str, Any] = cast(dict[str, Any], err) if isinstance(err, dict) else {}
    kind = str(info.get("error_type") or info.get("type") or "")
    if kind in ("authentication", "permission_denied", "authentication_error"):
        raise LLMAuthError("openrouter auth failed")
    if kind in ("invalid_request", "invalid_request_error"):
        raise LLMOutputInvalid("openrouter bad request")
    # Overloaded, rate limited, provider disconnects and anything unrecognised: retryable.
    raise LLMUnavailable(f"openrouter stream error: {kind or 'unknown'}")


class _MessagesStreamMapper:
    """Maps Anthropic-format SSE events (as OpenRouter ``/messages`` sends) to StreamEvents."""

    def __init__(self) -> None:
        self.started = False
        self._usage = [0, 0, 0, 0]  # input, output, cache read, cache write
        self._cost: Decimal | None = None

    def _snapshot(self) -> UsageEvent:
        u = self._usage
        return UsageEvent(u[0], u[1], u[2], u[3], self._cost)

    def _absorb(self, usage: Any, *, full: bool) -> None:
        if not isinstance(usage, dict):
            return
        u = cast(dict[str, Any], usage)
        for slot, name in (
            (0, "input_tokens"),
            (1, "output_tokens"),
            (2, "cache_read_input_tokens"),
            (3, "cache_creation_input_tokens"),
        ):
            val = _int_or_none(u.get(name))
            if val is not None and (full or val > 0):
                self._usage[slot] = val
        cost = _cost_of(u)
        if cost is not None:
            self._cost = cost

    def feed(self, ev: dict[str, Any]) -> list[StreamEvent]:
        self.started = True
        kind = ev.get("type")
        index = _int_or_none(ev.get("index")) or 0
        if kind == "error" or "error" in ev:
            _raise_stream_error(ev.get("error"))
        if kind == "message_start":
            msg = ev.get("message")
            self._absorb(msg.get("usage") if isinstance(msg, dict) else None, full=True)  # pyright: ignore[reportUnknownMemberType]
            return [self._snapshot()]
        if kind == "content_block_start":
            block = ev.get("content_block")
            return [
                BlockStart(index, cast(dict[str, Any], block) if isinstance(block, dict) else {})
            ]
        if kind == "content_block_delta":
            d = ev.get("delta")
            delta: dict[str, Any] = cast(dict[str, Any], d) if isinstance(d, dict) else {}
            dt = delta.get("type")
            if dt == "text_delta":
                return [BlockDelta(index, "text", str(delta.get("text", "")))]
            if dt == "input_json_delta":
                return [BlockDelta(index, "input_json", str(delta.get("partial_json", "")))]
            if dt == "thinking_delta":
                return [BlockDelta(index, "thinking", str(delta.get("thinking", "")))]
            if dt == "signature_delta":
                return [BlockDelta(index, "signature", str(delta.get("signature", "")))]
            return [BlockDelta(index, "other", "")]
        if kind == "content_block_stop":
            return [BlockStop(index)]
        if kind == "message_delta":
            self._absorb(ev.get("usage"), full=False)
            d = ev.get("delta")
            reason = cast(dict[str, Any], d).get("stop_reason") if isinstance(d, dict) else None
            return [self._snapshot(), MessageEnd(str(reason) if reason else None)]
        return []  # ping, message_stop, unknown


def _reasoning(model: str) -> dict[str, Any]:
    """Reasoning can use up max_tokens and leave the content empty, so switch it off.

    Larger Claude models refuse that. They get the lowest effort, and their callers must
    leave room for it in max_tokens.
    """
    if model.startswith("anthropic/") and "haiku" not in model:
        return {"effort": "low"}
    return {"enabled": False}


class OpenRouterProvider:
    def __init__(
        self,
        api_key: SecretStr | None,
        timeout_s: float,
        base_url: str = DEFAULT_BASE_URL,
        client: httpx.AsyncClient | None = None,
        *,
        retries: int = _MAX_RETRIES,
    ) -> None:
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._messages_url = base_url.rstrip("/") + "/messages"
        self._client = client
        self._retries = retries

    def available(self) -> bool:
        return self._api_key is not None and self._api_key.get_secret_value() != ""

    def supports_agent_stream(self, model: str) -> bool:
        # Agent chat carries personal data: free models may log or train on prompts.
        return bool(model) and ":free" not in model and model != "openrouter/free"

    async def stream_round(
        self,
        *,
        model: str,
        system: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        messages: list[MessageParam],
        max_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        """One streamed agent round over OpenRouter's Anthropic-compatible ``/messages``.

        That endpoint takes and returns Anthropic content blocks, so thinking blocks (with
        signatures), tool_use blocks and per-block ``cache_control`` pass through unchanged and
        the event stream matches the Anthropic provider's. Privacy: ``:free`` models are refused
        and ``provider.data_collection`` is ``deny``. Message content is never logged.
        """
        if self._api_key is None or not self.available():
            raise LLMUnavailable("OPENROUTER_API_KEY not set")
        if not self.supports_agent_stream(model):
            raise LLMUnavailable("agent chat refuses free or unknown models")
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "stream": True,
            "system": list(system),
            "tools": list(tools),
            "messages": messages,
            "thinking": {"type": "between_tools"},
            "output_config": {"effort": "medium"},
            "provider": {"data_collection": "deny"},
        }
        headers = {
            **_APP_HEADERS,
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            "Accept": "text/event-stream",
        }
        timeout = httpx.Timeout(self._timeout_s, connect=5.0)
        owns = self._client is None
        client = self._client or httpx.AsyncClient(timeout=timeout)
        mapper = _MessagesStreamMapper()
        try:
            for attempt in range(self._retries + 1):
                try:
                    async with client.stream(
                        "POST", self._messages_url, json=payload, headers=headers, timeout=timeout
                    ) as resp:
                        code = resp.status_code
                        if code in (401, 403):
                            raise LLMAuthError(f"openrouter auth failed ({code})")
                        if code in (402, 408):  # out of credits, request timeout
                            raise LLMUnavailable(f"openrouter status {code}")
                        if code == 429 or code >= 500:
                            if attempt == self._retries:
                                raise LLMUnavailable(f"openrouter status {code}")
                            delay = _retry_delay(resp, attempt)
                        elif code >= 400:
                            raise LLMOutputInvalid(f"openrouter bad request ({code})")
                        else:
                            async for line in resp.aiter_lines():
                                if not line.startswith("data:"):
                                    continue  # SSE comments (keep-alive), event names, blanks
                                data = line[5:].strip()
                                if data == "[DONE]":
                                    return
                                try:
                                    obj = json.loads(data)
                                except ValueError:
                                    # A lost delta could leave tool JSON valid but wrong.
                                    raise LLMOutputInvalid("malformed stream event") from None
                                if isinstance(obj, dict):
                                    for ev in mapper.feed(cast(dict[str, Any], obj)):
                                        yield ev
                            return
                except (httpx.RequestError, httpx.StreamError) as exc:
                    # Before any event this is safe to retry; after one it is a truncation.
                    if mapper.started or attempt == self._retries:
                        raise LLMUnavailable(type(exc).__name__) from exc
                    delay = _retry_delay(None, attempt)
                await asyncio.sleep(delay)
            raise LLMUnavailable("openrouter retries exhausted")  # pragma: no cover
        finally:
            if owns:
                await client.aclose()

    async def _post(self, payload: dict[str, Any]) -> httpx.Response:
        if self._api_key is None:
            raise LLMUnavailable("OPENROUTER_API_KEY not set")
        headers = {
            **_APP_HEADERS,
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",
        }
        timeout = httpx.Timeout(self._timeout_s, connect=5.0)
        owns = self._client is None
        client = self._client or httpx.AsyncClient(timeout=timeout)
        try:
            for attempt in range(self._retries + 1):
                resp: httpx.Response | None = None
                try:
                    resp = await client.post(
                        self._url, json=payload, headers=headers, timeout=timeout
                    )
                except httpx.TransportError as exc:
                    if attempt == self._retries:
                        raise LLMUnavailable(type(exc).__name__) from exc
                else:
                    code = resp.status_code
                    if code in (401, 403):
                        raise LLMAuthError(f"openrouter auth failed ({code})")
                    if code == 429 or code >= 500:
                        if attempt == self._retries:
                            raise LLMUnavailable(f"openrouter status {code}")
                    elif code >= 400:
                        raise LLMOutputInvalid(
                            f"openrouter bad request ({code})", request_rejected=True
                        )
                    else:
                        return resp
                await asyncio.sleep(_retry_delay(resp, attempt))
            raise LLMUnavailable("openrouter retries exhausted")  # pragma: no cover
        finally:
            if owns:
                await client.aclose()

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
            raise LLMUnavailable("OPENROUTER_API_KEY not set")
        if private and not self.supports_agent_stream(model):
            raise LLMUnavailable("personal data refused on free or unknown models")
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "reasoning": _reasoning(model),
            "messages": [
                {"role": "system", "content": system},
                *({"role": m["role"], "content": _flatten(m["content"])} for m in messages),
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "strict": True,
                    "schema": schema.model_json_schema(),
                },
            },
        }
        if private:
            payload["provider"] = {"data_collection": "deny"}
        resp = await self._post(payload)
        body: Any = None
        usage: dict[str, Any] = {}
        try:
            body = resp.json()
            usage = _usage_of(body)
            choice = body["choices"][0]
            content = choice["message"]["content"]
            parsed = schema.model_validate_json(content or "")
        except (ValueError, KeyError, IndexError, TypeError, ValidationError) as exc:
            log.warning("openrouter_invalid_output", model=model, error=type(exc).__name__)
            raise LLMOutputInvalid("openrouter output invalid", **_billed_usage(usage)) from exc
        details: dict[str, Any] = usage.get("prompt_tokens_details") or {}
        return ParsedResult(
            parsed=parsed,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            cache_read_tokens=int(details.get("cached_tokens") or 0),
            cache_write_tokens=0,
            model=str(body.get("model") or model),
            stop_reason=choice.get("finish_reason"),
            cost_usd=_cost_of(usage),
        )
