---
phase: 05-grounded-agent-memory-mvp-launch
plan: "05"
subsystem: agent
tags: [agent, tools, grounding, intent, injection, concurrency]
requires: ["05-01", "05-02", "05-03", "05-04", "05-13"]
provides:
  - "agent/loop.py: run_turn(engine, gateway, settings, owner, conversation_id, message, turn_key, embedder) -> AsyncGenerator[AgentEvent]"
  - "agent/events.py: Token, ToolStatus, Jobs, Done, Error"
  - "agent/tools.py: ToolExecutor for the four tools"
  - "agent/intent.py: save_intent, save_scope, stated_effects"
  - "services/job_details.py: get_active_job"
affects: [05-06, 05-07, 05-08, 05-12]
key-decisions:
  - "Writes are authorised value by value from the latest user message, and refused when unsure"
  - "save_job accepts only jobs a tool returned in this conversation; get_job_details accepts any open job"
  - "One turn at a time per conversation, held by a lease row; a second turn gets Error(rate_limited)"
  - "Agent searches pass no LLM gateway, so chat text cannot reach query parse or rerank"
requirements-completed: [AGENT-01, AGENT-03, AGENT-04, AGENT-05, AGENT-06, AGENT-08, MEM-06]
completed: 2026-12-23
---

# Phase 5 Plan 05: Bounded, grounded agent turn Summary

`run_turn` runs one chat turn against the real services: at most six model rounds, verified citations, writes only when the user asked for them, and one stored reply whether the turn completes, fails or is cut off.

## Contract for 05-06 (SSE)

- `run_turn` takes an extra `embedder` argument that is not in the plan.
- The last event is always one `Done` or one `Error`, unless the caller stops reading. A caller that stops early must `aclose()` the iterator or be cancelled; the reply is then stored once as `interrupted`.
- **Repeated `turn_key`:** the stored reply is replayed and nothing runs. If that turn is still running, `Error("rate_limited")`. Retrying an interrupted or failed turn needs a new key.
- **Second turn in a busy conversation:** `Error("rate_limited")`, nothing stored. The lease lasts 600 s, is refreshed each round and is released when the reply is stored, so only a dead process leaves it to run out.
- An unknown or foreign conversation gives `Error("internal", "Conversation not found.")`; 05-06 should return 404 before streaming.
- No database connection is held while the model streams.

## Write authorisation

Only the latest user message is read, never tool results, notes or summaries.

- **Preferences:** each value must be stated in the message with the same polarity. The memory carries `source_message_id`, so extraction does not store it twice.
- **Saves:** the job must be the one the message points at ("the second one", "the Razorpay one", "job 22"). "Best" or "top" means the first result. Advice questions ("should I save it?") and "save one" out of several are refused. The tool result names the saved job from its record.
- **Cost:** some real requests are refused and need a follow-up message. 05-07 should measure both kinds of mistake.
- **Known gap:** in "find python jobs and save them all", "them" is read as the previous reply's cards, not the new results. Saving the new ones is refused.

## Deviations

- `agent/intent.py` is new; the plan had one save-verb regex in `tools.py`.
- `search()` gained `merge_preferences` and `min_salary_inr` options, because the tool's filters already hold the user's preferences.
- `context.py` replays stored reply text after its tool results, matching the order in which it was written.
- The branch's narrow stream-filter fix (0601165) was replaced at merge by main's broader one (0e36606); both sets of tests were kept.
- The orchestrator finished the plan after the executor lost its connection: the last save fixes, the merge of main and this summary.

## Commits

- 0601165: stream filter fix (superseded)
- a13d83e, ecbda06: tools and intent checks (test, then code)
- 281968f, 8a409e2: turn loop (test, then code)
- 7ff29e5, a65eb33: write authorisation after security review (test, then code)
- dec35a4: merge of main and final save fixes

## Checks

At dec35a4: the full backend suite passes (1,640 passed, 3 deselected, 109 files). Ruff, format and pyright clean; OpenAPI check passes; one Alembic head (0014).

## Not proven

Everything here ran against scripted providers. Whether the live model calls the tools as instructed, and how often the intent gate refuses real requests, is open until the live run in 05-12.
