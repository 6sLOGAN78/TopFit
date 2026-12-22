---
phase: 05-grounded-agent-memory-mvp-launch
plan: "13"
subsystem: memory
tags: [memory, preferences, ranking, api, openapi]
requires: ["05-01", "05-02"]
provides:
  - "services/memory.py: PreferenceEffect, add_memory, list_memories, delete_memory, effective_preferences, structured_to_effects, reconcile_explicit_edit"
  - "GET /api/memory, DELETE /api/memory/{memory_id}, generated MemoryView and MemoryEffectView"
affects: [05-04, 05-05, 05-07, 05-10]
key-files:
  created:
    - backend/ranker/services/memory.py
    - backend/ranker/api/memory.py
    - backend/tests/test_memory_effects.py
  modified:
    - backend/ranker/services/profiles.py
    - backend/ranker/services/profile_models.py
    - backend/ranker/services/interactions.py
    - backend/ranker/services/recommendations.py
    - backend/ranker/api/__init__.py
    - docs/openapi.json
    - web/src/lib/api
key-decisions:
  - "user_profiles.preferences stays the explicit baseline; memory effects are layered on at read time"
  - "An explicit salary edit overrides every active salary effect, not only the newest"
requirements-completed: [MEM-05, MEM-06, UI-09, MEM-02]
completed: 2026-12-22
---

# Phase 5 Plan 13: Typed, reversible memory effects Summary

Memory effects cover all 11 `Preferences` fields, are layered over the user's explicit preferences at read time, and can be listed and deleted through an owner-scoped API.

## Commits
- 96ce8da: failing tests for Task 1 (RED)
- c93b779: Task 1, memory service and wiring (GREEN)
- 5a6ea26: Task 2, memory API, OpenAPI, web SDK and API tests (tests and code in one commit; no separate RED run for Task 2)

## Results
- Full backend suite in two parallel parts: 699 passed, 1 deselected; 695 passed, 2 deselected (107 files).
- ruff check, ruff format check and pyright clean. `openapi_export --check` passes.
- Web: `gen:api`, typecheck, lint, format check and 58 vitest tests pass.
- For each of the 11 fields, add then delete restores the baseline preferences and `profile_hash`.
- "no fintech" and "no early-stage" reorder the real feed (GET /api/recommendations), and delete restores the order.

## Deviations from Plan

**1. [Rule 3 - Blocking] Edited `services/recommendations.py`; the `git diff --quiet` acceptance criterion is not met**
- The plan assumed `load_feedback` was enough. It only carries skip signals and a hash. `load_context` reads `user_profiles.preferences` itself and ranking uses that, so memories would not have changed ranking.
- Fix: `load_context` now passes the row's preferences through `effective_preferences` (one import, one changed argument). `Context.filters` and its salary logic are untouched.
- Evidence: with the file reverted, both order tests and the no-profile-row test fail.

**2. [Rule 1] Explicit salary edit overrides all active salary effects**
The plan said to override "that effect". An older effect would then have beaten the user's new value.

**3. [Rule 1] Removals are detected against the effective view, and cities are capped at 10**
`Preferences.cities` allows 10. Baseline plus memory cities could exceed it and fail validation on every read. Baseline cities come first, so extra memory cities do not apply, and they are not treated as user removals.

**4. [Rule 3] `profile_hash` and `canonical_skills` moved to `profile_models.py`**
This avoids a `profiles` / `memory` import cycle. Both names are still importable from `profiles`.

**5. Smaller choices**
- `add_memory` SHA-256 hashes `source_key` itself, so the guard table only ever holds a hash.
- `list_memories` omits overridden effects, since they no longer apply.
- Effect values for `must_have_skills` are canonicalised like explicit ones.
- A `source_message_id` that is not the owner's is stored as NULL.

## Notes for later plans
- 05-10: refetch the profile after deleting a memory, and after chat adds one. A preferences form loaded before the change and submitted in full afterwards would keep a deleted value as explicit, or override a newly added one.
- 05-04: `delete_memory` clears summaries, but a summary task already running could write the old text back.

## Unproven
- Concurrent add, delete and profile edit are serialised by a profile row lock; no concurrency test exercises it.
- Nothing calls `add_memory` in production yet (05-04 and 05-05).

## Known Stubs
None.

## Self-Check: PASSED
The three created files exist, and commits 96ce8da, c93b779 and 5a6ea26 are in `git log`.
