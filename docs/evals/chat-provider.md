# Chat provider: prompt caching and live probe

Status: offline gateway work done in plan 05-02. Live numbers are filled in by plan 05-12, not here.

## Prompt-cache minimum (confirmed from the docs)

Source: https://platform.claude.com/docs/en/build-with-claude/prompt-caching ("Cache limitations", minimum prompt length table), fetched 2026-12-22.

| Minimum prompt length | Models (relevant rows) |
|---|---|
| 512 tokens | Claude Sonnet 5.5, Claude Haiku 5.5 |
| 1,024 tokens | Claude Sonnet 5, Claude Sonnet 4.6 |
| 4,096 tokens | Claude Opus 4.6/4.5, Claude Haiku 4.5 |

The agent model (`LLM_MODEL_AGENT`, default `claude-sonnet-5-5`) is therefore documented at 512 tokens. The earlier plan figure of 1024 was a conservative floor and the 512 value is confirmed from the docs. Below the minimum the prompt is processed uncached with no error, and both `cache_creation_input_tokens` and `cache_read_input_tokens` are 0.

## Sizing rule

- The static prefix (tools plus `system.md`, ending with `cache_control: ephemeral`) must estimate at least 1.5 x 1024 = 1536 tokens for any model. The estimate is `ceil(len(json(tools) + system) / 4)`, which can undercount, so the target keeps a wide margin over the documented 512.
- Unknown model ids assume 4096 (`CACHE_MIN_DEFAULT_TOKENS`). The request is still built; no caching is expected and the probe below reports it.
- Private per-user context goes after the breakpoint so it never invalidates the cached prefix.
- Measured estimate for `agent-v1` on 2026-12-22: 3086 estimated tokens (asserted `>= 1536` by `test_static_prefix_clears_cache_target`).

## Live probe (opt-in)

```
cd backend && ANTHROPIC_API_KEY=... uv run pytest -m llm tests/test_agent_gateway_live.py
```

Two calls, `max_tokens` 64. It sends the real static prefix twice and asserts the second call has `cache_read_input_tokens > 0`. On a zero read it fails and prints the cold and warm usage. Report zero honestly: if caching does not activate, record the zero here rather than adjusting the probe. Deselected by default; the default suite never constructs an Anthropic client.

## OpenRouter path (owner-approved scope addition to 05-02)

With `LLM_PROVIDER=openrouter`, agent chat uses `OPENROUTER_AGENT_MODEL` (default `anthropic/claude-sonnet-5.5`). `OPENROUTER_MODEL` still serves search, parse and rerank unchanged.

Docs read on 2026-12-22 (openrouter.ai/docs, all fetched successfully):

- Model slug and price: `https://openrouter.ai/api/v1/models` lists `anthropic/claude-sonnet-5.5` at prompt 2e-6, completion 1e-5, cache read 1e-7, cache write (5m) 2.5e-6 USD per token. This matches `backend/config/llm_prices.yaml`.
- Endpoint: the Anthropic-compatible `POST /api/v1/messages` (OpenAPI at `api/api-reference/anthropic-messages/create-a-message`). It accepts `stream`, block-level `cache_control`, `thinking` including `between_tools`, `output_config.effort`, strict tools and `provider` preferences, and streams Anthropic-format events. It was chosen over `/chat/completions` because it keeps thinking blocks with signatures and tool_use blocks as raw Anthropic content, so they pass back between rounds unchanged. The chat-completions route would need `reasoning_details` translation (documented in `guides/best-practices/reasoning-tokens`) which is lossier.
- Privacy: `provider.data_collection: "deny"` (`features/provider-routing`) is sent on every request, and `:free` models are refused (LLMUnavailable, before any request or reservation). Message content is never logged.
- Caching: `features/prompt-caching` documents explicit per-block `cache_control` for Anthropic models, 5 minute TTL by default, provider sticky routing, and cached-token reporting. Sonnet 5.5 minimum is 512 tokens there too. The breakpoint is on the last static system block, as for the direct Anthropic path. On `/messages`, cached tokens come back as `cache_read_input_tokens` and `cache_creation_input_tokens` in the Anthropic usage object (the chat-completions route reports `prompt_tokens_details.cached_tokens`/`cache_write_tokens` instead).
- Errors: `api-reference/streaming` documents that errors after the 200 is committed arrive as SSE events and that SSE comment lines (`: OPENROUTER PROCESSING`) must be skipped. The `/messages` schema defines an `error` event with `error_type`. Pre-stream 429 and 5xx are retried, 401/403 map to LLMAuthError.
- Cost: a `cost` field exists on the non-streaming `/messages` usage schema. The streamed `message_delta` usage schema does not list it, so whether a streaming reply carries `cost` is unproven. Settlement uses the reported cost when present but never less than the token-priced cost. A round that does not finish (error, drop, bad tool JSON, cancellation) settles at no less than the reserved worst case, because mid-stream usage does not yet count the generated output; 4xx, 429 and 5xx before the stream release the reservation.

Not proven without a live call: that `between_tools` thinking and `strict` tools are accepted by the routed upstream, that cache reads actually appear over this route, and whether streamed usage carries `cost`.

## Results

Not run in this plan (including the OpenRouter variant). To be recorded by 05-12.
