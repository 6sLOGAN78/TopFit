---
phase: 05-grounded-agent-memory-mvp-launch
plan: "04"
subsystem: agent-memory
tags: [memory, extraction, context, summary, privacy, tasks]
requires: ["05-01", "05-02", "05-13"]
provides:
  - "services/memory_extraction.py: MemoryOp, MemoryExtraction, extract_and_apply, enqueue_extraction"
  - "agent/context.py: build_context, AgentContext, summarize_conversation"
  - "Task kinds memory_extract and conversation_summary"
  - "LLMGateway.structured(private=...), now required"
affects: [05-05, 05-07, 05-10, 05-12]
key-files:
  created:
    - backend/ranker/services/memory_extraction.py
    - backend/ranker/agent/context.py
    - backend/tests/test_memory_tasks.py
  modified:
    - backend/ranker/llm/client.py
    - backend/ranker/llm/providers
    - backend/ranker/services/memory.py
    - backend/ranker/services/conversations.py
    - backend/ranker/services/profiles.py
    - backend/ranker/tasks/handlers.py
    - backend/ranker/tasks/queue.py
    - .env.example
key-decisions:
  - "A chat message is used up once extracted or once a memory from it is deleted, so replays write nothing"
  - "The summary write is conditional on the conversation row's xmin; no migration"
  - "Memories and the summary are a JSON-encoded user-role note, not part of the system block"
  - "The summariser sees user messages and cited job ids only"
requirements-completed: [MEM-01, MEM-02, MEM-03, MEM-05, MEM-06]
completed: 2026-12-23
---

# Phase 5 Plan 04: Typed memory extraction and bounded agent context Summary

Each user message can be extracted once into typed, reversible memories on the task queue, and `build_context` returns the profile and preferences, up to 30 memories, a running summary and whole recent turns within 6000 tokens.

## Action needed before deploy

With `LLM_PROVIDER=openrouter`, `OPENROUTER_MODEL` must now be a **paid** model. The default in `.env.example` and `settings.py` is a `:free` one. On a free model:

- resume upload returns the existing 503 `provider_unavailable` ("enter your details manually");
- memory extraction and summary tasks are postponed, then abandoned after 7 days;
- job enrichment, query parsing and reranking behave as before.

The production value was not checked (`.env` was not read).

## Commits

- 82c46a6, 4ac448b: private structured calls (test, then gate)
- b6e9aab, fce11c3: typed extraction (test, then code)
- b40deba: resume parsing marked private
- e62866f: `private` required on every `structured` call
- 8f428ae, 7429c44: bounded context and summary (test, then code)
- 55beacd: untrusted text moved out of the system block (security review)
- 88b8e15: comment on the non-private query-parse call
- 639764f: chat memory modules imported on first task

## Behaviour to know

**Deleted facts are not erased from the chat.** The original messages still contain them. The recent window sends those messages to the chat model verbatim, and the summariser reads the user's older messages again when it rebuilds. The only protection for the rebuilt summary is a prompt instruction to state personal facts only if they are in `allowed_facts` (the active memories). Tests prove the deleted memory is absent from `allowed_facts`, not that a real model obeys.

**Summary and deletion race.** The task reads `xmin` of the conversation row before anything else, and `set_summary` updates only if it is unchanged and the watermark advances. `delete_memory` rewrites every conversation row, including NULL to NULL, so both cases are detected. Tested with and without an existing summary, and with the write blocked behind an uncommitted delete. Any other update to the row (a new message) also voids the write. The task then retries after 60 s, and summary tasks start 60 s after they are queued.

**Privacy.** `private=True` refuses free models and the `jev` provider before anything is reserved or sent, and sends `provider.data_collection: "deny"` on OpenRouter. It applies to resume parsing, memory extraction and summaries. Enrichment, eval grading, query parse, rerank, ablation and the rerank benchmark pass `private=False`. Chat uses `run_tools`, which already had this gate. No message, memory or model output is logged.

**Untrusted text.** The system block holds only the profile fields and preferences, JSON-encoded. Memories and the summary are the first entry of `AgentContext.messages`, delimited by `<untrusted_notes>`, with line separators and `<` escaped. Encoding stops forged lines and sections. It does not stop a model from being persuaded by the words.

## Deviations from Plan

1. [Rule 2] `delete_memory` marks the source message of each deleted memory as used, so a delayed or in-flight extraction cannot restore it. The plan's content-based `source_key` alone would not survive a reworded model reply.
2. [Rule 3] `queue.enqueue_on` added so tasks commit with their data and carry `user_id`.
3. [Rule 2] Deferral does not consume attempts, so the planned "dead after max attempts" could not happen. Tasks double their delay (60 s to 6 h) and are abandoned after 7 days.
4. Coordinator additions: private gate, resume fix, required `private`, notes message, summariser input limited. The last one is stricter than asked: assistant prose is left out too, because it can quote job text.
5. `extract_and_apply` takes `(engine, gateway, settings, owner, message_id)` as in the task text, not `(task)` as in the frontmatter. `settings` is unused.
6. The newest turn is kept even if it alone exceeds 6000 tokens. A summary run reads at most about 12000 tokens and reschedules itself for the rest.
7. `update` and `delete` ops are ignored and logged by count (MEM-04, Phase 6).

## For 05-05

- Call `build_context` inside a transaction, or the summary task is lost.
- `messages[0]` may be the notes message. It is followed by the first user turn.
- The `update_preferences` tool **must pass `source_message_id`** to `add_memory`. Without it, deleting that memory does not stop a delayed extraction from recreating it.
- The tool and the extraction can both store the same fact from one message. This is not deduplicated.
- History replays tool blocks only when an assistant row's `tool_calls` holds `tool_use` blocks and the following `tool` rows hold matching `tool_result` blocks in `tool_calls`. Otherwise only the text is sent.
- Stored `token_count` is trusted by the window, so it must mean the size of that message, not the round's output usage.
- A search built from chat would reach the query-parse fallback with `private=False`. The tool must pass complete structured filters or disable that fallback (see the comment in `search/parse.py`).

## Verification

- ruff, format check and pyright clean; `openapi_export --check` passes (no API change).
- Full suite on 639764f (`suite.sh`, 108 files): 9 of 10 parts passed. The tenth had 170 passed and 2 failed, both `test_worker_heartbeats_and_exits_cleanly`. Rerunning that part gave one more identical failure, then 172 passed.
- That test allows 3 s for startup and the first heartbeat. Under load average 8 to 10, startup took 1.85 to 3.06 s on the base commit and 1.87 to 2.96 s on HEAD (six samples each), so the margin is thin without this plan too.
- An earlier suite run failed widely because the disk was 99% full (`DiskFull` in the test Postgres).

## Unproven

- No live model call. Unknown: that the chosen paid OpenRouter model accepts the strict `MemoryExtraction` schema, that a `data_collection: deny` route exists for it, extraction quality, and whether 512 output tokens is enough (truncation retries five times, then the task is dead).
- Nothing calls `enqueue_extraction` or `build_context` in production until 05-05.

## Known Stubs

None.

## Self-Check: PASSED

The three created files exist and the commits above are in `git log`.
