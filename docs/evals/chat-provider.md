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

## Results

Not run in this plan. To be recorded by 05-12.
