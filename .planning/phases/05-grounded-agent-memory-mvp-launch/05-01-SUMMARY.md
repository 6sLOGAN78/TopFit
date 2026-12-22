---
phase: 05-grounded-agent-memory-mvp-launch
plan: "01"
subsystem: chat-storage
tags: [migration, conversations, erasure, openapi]
requires: ["05-00"]
provides:
  - "Migration 0014_chat_memory (5 tables, single head)"
  - "services/conversations.py and /api/conversations list/detail/delete"
  - "search.service.job_cards public helper"
key-files:
  created:
    - backend/migrations/versions/0014_chat_memory.py
    - backend/ranker/services/conversations.py
    - backend/ranker/api/conversations.py
    - backend/tests/test_chat_storage.py
  modified:
    - backend/ranker/services/erasure.py
    - backend/ranker/search/service.py
    - backend/ranker/api/__init__.py
    - backend/tests/test_erase_guest.py
    - docs/openapi.json
    - web/src/lib/api
requirements-completed: [MEM-02, UI-09, AGENT-03]
duration: n/a
completed: 2026-12-22
---

# Phase 5 Plan 01: Chat and memory schema, conversation API Summary

Migration 0014 adds conversations, messages, user_memories, memory_effects and memory_source_guards (all cascading from users), with an owner-scoped conversation API whose detail response rebuilds job cards from records so `[[job:ID]]` citations resolve after reload.

## Commits
- 0becd8c: migration 0014 and erasure inventory (OWNED_TABLES, erase test seeds new tables)
- 04d39ab: conversation service, API, job_cards, OpenAPI and web SDK regeneration, tests

## Results
- Alembic: one head (0014); upgrade/downgrade/upgrade round trip tested.
- Replayed (conversation, turn_key, role) stores once; foreign GET/DELETE return 404 `not_found`; DELETE without CSRF is 403; all endpoints send `Cache-Control: private, no-store`.
- Detail excludes tool messages; closed jobs are still carded and listed in `closed_job_ids`.
- Erasure clears all five tables per guest. 18 tests pass (chat storage, openapi contract, erase guest); ruff and pyright clean; web `gen:api` and `typecheck` pass.

## Deviations
- Task 2's `git pull --rebase` skipped per orchestrator (c04c933 already in base).
- Task 1 and 2 tests live in one file (`test_chat_storage.py`), committed with task 2.
- [Rule 1] `append_message` bumps `updated_at` with `clock_timestamp()` instead of `now()`: `now()` is the transaction start, which made list ordering tie within one transaction.
- Detail cards use the union of `cited_job_ids` and `[[job:ID]]` markers in assistant text; IDs are looked up in the jobs table only, so cards come from records.
- web `node_modules` was absent in the worktree; used a temporary symlink to the main checkout's modules for gen:api/typecheck, then removed it.

## Semgrep note
Semgrep flagged the f-string DDL in `0014_chat_memory.py` (the `memory_effects` CREATE TABLE and the `DROP TABLE {table}` loop). Both interpolate only module-level constants (`_FIELDS`, and a fixed literal tuple of table names), never input. Added `# nosemgrep` comments with that justification.

## Known Stubs
None.

## Unresolved gates
- Full `make test` / `make typecheck` not run, only the targeted suites.

## Self-Check: PASSED
Files and commits 0becd8c, 04d39ab exist.
