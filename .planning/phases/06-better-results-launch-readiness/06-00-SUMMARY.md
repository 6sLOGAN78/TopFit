---
phase: 06-better-results-launch-readiness
plan: "00"
subsystem: planning
tags: [gate, migrations, drift]
provides:
  - "FEEDBACK_REVISION 0015 and IMPRESSIONS_REVISION 0016"
  - "Drift table for every later Phase 6 plan"
requirements-completed: []
completed: 2026-12-23
---

# Phase 6 Plan 00: Gate Summary

**Phase 5 is verified and there is one Alembic head (0014). No drift row needs a replan, so all waves can run.**

## Gate evidence

| Check | Result |
|---|---|
| 05-VERIFICATION.md | `status: passed` |
| `uv run alembic heads` | `0014 (head)`, one head |
| Commit checked | `a90ee33` (production runs `bec980d`) |

## Migration numbers

| Name | Revision | down_revision | File suffix | Plan |
|---|---|---|---|---|
| BASE_HEAD | 0014 | 0013 | `_chat_memory.py` | - |
| FEEDBACK_REVISION | 0015 | 0014 | `_feedback_vector.py` | 06-03 |
| IMPRESSIONS_REVISION | 0016 | 0015 | `_job_impressions.py` | 06-07 |

## Drift

| File | Plan assumed | Exists now | Affects | Status |
|---|---|---|---|---|
| search/service.py | `_cursor_page`, `_make_cursor`, `_INSERT_LOG` | All present. `_cursor_page` also filters saved and skipped ids and checks owner, surface and profile_hash. `job_cards(conn, ids)` returns (cards, closed ids) | 04, 05, 06 | OK |
| services/interactions.py `record` | The only writer of job_state | Still true: the chat agent (`agent/tools.py`) and `api/interactions.py` both call `record`. There is no `unskip` | 03 | OK |
| services/recommendations.py | `Context`, `load_context`, `personalize` | Present. Preferences now go through `effective_preferences` (chat memories), and `dislikes(company_key, job_industry, job_stage)` was added | 03, 04 | OK |
| tasks/queue.py | Maybe a connection-level enqueue | `enqueue_on(conn, ..., user_id=)` exists: use it, do not add `enqueue_in`. `enqueue(engine, ...)` does **not** take or set `user_id` | 01, 03 | OK |
| tasks/handlers.py | Task kinds unknown | `enrich_job`, `enrich_backlog`, `ingest`, `expire_ttl`, `boards_recheck`, `memory_extract`, `conversation_summary`. The last two are user-facing and join `feedback_recompute` in the fast lane | 01, 03 | OK |
| tasks/consumer.py, worker/__main__.py | One consumer | Still one consumer, claiming one task at a time. A handler can `defer` a task | 03 | OK |
| services/erasure.py | `OWNED_TABLES`, buckets | Adds conversations, messages, user_memories, memory_effects, memory_source_guards. Deletes buckets `search:g:<id>`, `chat:g:<id>`, `chat:u:<id>` | 07, 11 | OK |
| services/job_details.py | Exports to keep | `get_active_job(conn, job_id)`, used by the agent's `get_job_details` | 06 | OK |
| search/ratelimit.py | Helper names | `_hit_on(conn, ...)`, `_hit(engine, ...)`, `client_ip`, `normalize_ip`, `_ip_bucket`, `rate_limit_search`, `check_chat_limit` | 07 | OK |
| settings.py, .env.example | Field list | Adds `openrouter_agent_model`, the chat limits and Sentry fields. `HN_ENABLED` is free | 02 | OK |
| web `JobCard` | Props | `job, now, actions, closed, personal, headingId`. Used by job-list, results-list and chat-jobs | 03, 06, 07 | OK |
| web `JobList` | Refetch after a mutation | Same, plus focus handling (`next` ref) and an `announcement` status. 06-03 replaces both | 03, 05 | OK |
| web `ResultsList` | Props | `state, onSearch, onApply` | 05, 07 | OK |
| site-header.tsx | Nav | Links include Chat and Profile; layout.tsx has a skip link | 11 | OK |
| e2e `MATRIX`, `installMocks` | Shapes | `MATRIX` maps a route to its states: search, onboarding, feed, saved, chat, profile. `installMocks(page, route, state, problems)` aborts requests to other hosts | 03, 05, 06, 07, 11 | OK |
| ci.yml | Job names | backend, web, schemathesis, eval-gate, deploy-config, images, gate, deploy. `images` needs backend, web, deploy-config and eval-gate | 08, 09 | OK |
| Makefile | Targets | `audit` and `backup-test` are free | 08, 09 | OK |
| LLM purposes | Unknown | agent_turn, conversation_summary, memory_extract, resume_parse, guest_rerank, eval_grade, eval_judge, plus query parsing and job enrichment | 02, 11 | OK |
| Production LLM | Owner to confirm in 06-12 | OpenRouter: `anthropic/claude-sonnet-5.5` for chat and `anthropic/claude-haiku-5.5` for small calls (Phase 5 launch evidence). Search text can go to the model through query parsing | 11, 12 | OK |

## Issues Encountered

`evals/data/job_pool_snapshot.jsonl.gz` is not on this machine. It lives in the private evaluation repository. 06-01 can finish without it. Without it 06-04 is blocked, and RANK-09 and RANK-10 stay open.

## Self-Check: PASSED

Both verify commands exit 0. No product code changed.
