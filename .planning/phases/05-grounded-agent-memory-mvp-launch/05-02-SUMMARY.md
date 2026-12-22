---
phase: 05-grounded-agent-memory-mvp-launch
plan: "02"
subsystem: agent-llm-gateway
tags: [agent, llm, streaming, prompt-caching, tools]
requires: ["05-00"]
provides:
  - "LLMGateway.run_tools streaming strict-tool round primitive"
  - "TOOL_SPECS (search_jobs, get_job_details, update_preferences, save_job)"
  - "StructuredPref typed preference patch"
  - "agent-v1 static system prompt"
affects: [05-03]
tech-stack:
  patterns: ["per-round budget reservation", "provider-neutral stream events"]
key-files:
  created:
    - backend/ranker/agent/__init__.py
    - backend/ranker/agent/schemas.py
    - backend/ranker/agent/prompts/system.md
    - backend/tests/test_agent_gateway.py
    - backend/tests/test_agent_gateway_live.py
    - docs/evals/chat-provider.md
    - backend/tests/test_agent_gateway_openrouter.py
  modified:
    - backend/ranker/llm/schemas.py
    - backend/ranker/llm/client.py
    - backend/ranker/llm/providers/__init__.py
    - backend/ranker/llm/providers/anthropic.py
    - backend/ranker/llm/providers/fake.py
    - backend/ranker/llm/providers/openrouter.py
    - backend/ranker/settings.py
    - backend/config/llm_prices.yaml
    - .env.example
requirements-completed: [AGENT-01, AGENT-08, AGENT-09]
duration: "n/a (session restarted mid-plan)"
completed: 2026-12-22
---

# Phase 5 Plan 02: Gateway tool loop primitive Summary

Streaming, strict-tool, budget-reserved `LLMGateway.run_tools` (one model round per call) plus four owner-free tool schemas and a cache-eligible static prompt.

## Commits

- fe08d28: tool schemas, StructuredPref, system.md
- 1998602: `feat(05-02): LLMGateway.run_tools streaming tool loop with per-round reservation`

## What was built

- `run_tools` reserves before opening the stream, parses tool JSON only at block stop, never yields thinking, returns raw assistant blocks (thinking + signature) in `RoundEnd`, and settles exactly once (completion, failure, cancel) including cache read/write tokens. A round-2 refusal sends no request and leaves no pending row.
- System blocks: static text with `cache_control: ephemeral`, then an uncached private block. No sampling parameters.
- Provider protocol gained `supports_agent_stream` and `stream_round`; Anthropic, fake (scripted rounds, records requests) and OpenRouter (see the scope addition below) implement them.

## Prompt-cache minimum

Confirmed from the Anthropic prompt-caching docs on 2026-12-22 (fetched successfully): 512 tokens for Sonnet 5.5 and Haiku 5.5. Recorded in `CACHE_MIN_PREFIX_TOKENS` and `docs/evals/chat-provider.md`. The 1536-token target (1.5 x 1024) is kept as a margin because the chars/4 estimate can undercount. Measured estimate for the prefix: 3086 tokens. Unknown models assume 4096.

## Deviations from Plan

- [Rule 2] `CACHE_MIN_PREFIX_TOKENS` uses the confirmed 512 rather than the plan's provisional 1024; the 1536 target and test are unchanged.
- [Rule 3] OpenRouter provider first got stub streaming methods to satisfy the extended Provider protocol; the scope addition below replaced them.

## Scope addition (owner-approved): agent chat over OpenRouter

Added after the two planned tasks, at the owner's request (the owner has an OpenRouter key and no Anthropic key).

- Streams over OpenRouter's Anthropic-compatible `POST /api/v1/messages`, so `run_tools` sees the same events and thinking, signature and tool_use blocks pass back unchanged.
- New `OPENROUTER_AGENT_MODEL` (default `anthropic/claude-sonnet-5.5`, priced in `llm_prices.yaml`). Search, parse and rerank still use `OPENROUTER_MODEL`.
- Free models are refused before any request; `provider.data_collection: "deny"` is sent; message content is not logged.
- Settlement: the larger of reported `usage.cost` and token-priced cost. On the OpenRouter path, an unfinished round with partial usage settles at no less than the reserved worst case, which over-counts on purpose. The direct Anthropic path is unchanged.
- A corrupt stream event fails the round; 402 and 408 map to LLMUnavailable.

Docs verified on 2026-12-22: the public model list (slug and price), the `/messages` OpenAPI page, prompt caching, streaming errors, provider routing (`data_collection`) and reasoning preservation. Details are in `docs/evals/chat-provider.md`.

## Verification

- Full backend suite after the scope addition: 1342 passed, 3 deselected. ruff clean; pyright clean on `ranker` and the agent gateway tests.
- `uv run pytest -q tests/test_agent_gateway_live.py` reports the probe deselected.

## Unresolved gates

- Live cold/warm cache probe not run; to be run and recorded by 05-12. It can now use `OPENROUTER_API_KEY`.
- OpenRouter streaming is proven only against mocked HTTP. Unproven live: that `between_tools` thinking and strict tools are accepted upstream, that cache reads appear, that streamed usage carries `cost`, the real event and error shapes, and that a `data_collection: deny` route exists for the model.
- `AnthropicProvider.stream_round` is unit-untested against the real SDK event types (only exercised through the fake transport); the live probe covers it.

## Known Stubs

None.

## Self-Check: PASSED
