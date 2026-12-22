---
phase: 05-grounded-agent-memory-mvp-launch
status: planning
---
# Grounded chat, memory and launch research

Basis for planning is the Phase 5 roadmap, its 20 IDs in REQUIREMENTS.md and SPEC §§11–14. Use canonical IDs from REQUIREMENTS.md where SPEC numbering differs. No separate CONTEXT or AI-SPEC. Phase 4 is a dependency in progress. Before execution check its final summaries, migration head, API export, erasure inventory, auth wrapper, service names, preference merge rules and benchmark decisions. Do not assume any planned interface is already deployed.

## Provider contract

The repository selects claude-sonnet-5-5 in backend/ranker/settings.py. The installed SDK exposes ThinkingConfigBetweenToolsParam and streaming MessageCreateParams. This is the proposed single Messages request for a synthetic schema probe. Replace the one tool with all four strict definitions for the integration test. Use the gateway, keep credentials out of fixtures and never turn the probe into a real write.

```json
{
  "model":"claude-sonnet-5-5","max_tokens":1024,"stream":true,
  "thinking":{"type":"between_tools"},"output_config":{"effort":"medium"},
  "tools":[{"name":"get_job_details","description":"Read an indexed job by ID.",
    "strict":true,"input_schema":{"type":"object","properties":{"job_id":{"type":"integer"}},"required":["job_id"],"additionalProperties":false}}],
  "system":[{"type":"text","text":"Only use the supplied job records.","cache_control":{"type":"ephemeral"}}],
  "messages":[{"role":"user","content":"Show details for indexed job 42."}]
}
```

Use medium effort for this model and omit forced tool choice. Recheck model support when changing providers. [Anthropic model errors](https://platform.claude.com/docs/en/api/errors) and [effort](https://platform.claude.com/docs/en/build-with-claude/effort).

Set strict on each tool, restrict nested objects and validate the completed payload again for ownership, user intent, allowed values and bounds. Buffer partial JSON per block index and parse at block stop. Continue with the original assistant content and a user message containing matching tool_result blocks first. Do not emit internal model blocks to the browser. [Strict tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/strict-tool-use) and [stream events](https://platform.claude.com/docs/en/build-with-claude/streaming).

Keep a stable tools array and static system block before the cache boundary. Append private state afterwards. The small probe tests request structure only. A warm hit depends on an eligible prefix and cache lifetime. Measure cache creation and read usage, reporting zero honestly. [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching).

These fields were checked against documentation and local types. Combined live acceptance, cache savings and latency are unmeasured. Use a bounded synthetic provider test during execution.

## Service decisions

- FastAPI supports named events via EventSourceResponse and ServerSentEvent. Use a credentialed POST with the existing CSRF header and fetch reader. Keep the server event name tool_status from SPEC §11.4. [FastAPI SSE](https://fastapi.tiangolo.com/tutorial/server-sent-events/).
- deploy/Caddyfile already separates /api from compressed web traffic and flushes immediately. Test through the public hostname before changing it. api/health.py is mounted under /api, so the external liveness target is /api/healthz.
- Model text cannot supply job cards. Use an allowed set of conversation tool IDs and a streaming parser with a safe text policy. Only display job facts rendered from records. Count rejected attempts separately from delivered violations.
- Derive current preferences from explicit edits and attributable effects. A synchronous tool update and asynchronous extraction for the same fact must share an identity. Deletion invalidates summaries and cached results. Do not infer a deleted preference again from older turns.
- Defer advanced tools, full conflict history, account work and the 25-scenario evaluation to Phase 6. A guest retains memory across conversations in the same valid session.
