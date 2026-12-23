---
phase: 06-better-results-launch-readiness
plan: "03"
subsystem: ranking
tags: [feedback, rocchio, tasks, undo, accessibility]
requires:
  - phase: 06-00
    provides: "FEEDBACK_REVISION 0015, enqueue_on"
provides:
  - "user_profiles.feedback_vector, filled by the feedback_recompute task"
  - "RankUser.feedback_vector in personal search and the feed (weight still 0.05)"
  - "unskip action; Undo on the feed; Remove and Undo on the saved page"
  - "Two worker lanes: consume_lanes and FAST_KINDS"
affects: [06-04, 06-05, 06-06, 06-07]
tech-stack:
  added: []
  patterns:
    - "Debounce with one dedupe key per version; tasks whose version is already covered exit early"
    - "A removed job stays in the query cache with gone: true, so Undo restores its position"
key-files:
  created:
    - backend/migrations/versions/0015_feedback_vector.py
    - backend/ranker/services/feedback_vector.py
    - backend/tests/test_feedback_vector.py
  modified:
    - backend/ranker/services/interactions.py
    - backend/ranker/services/recommendations.py
    - backend/ranker/tasks/queue.py
    - backend/ranker/tasks/consumer.py
    - backend/ranker/tasks/handlers.py
    - backend/ranker/worker/__main__.py
    - web/src/components/feed/job-list.tsx
    - web/src/components/search/job-card.tsx
key-decisions:
  - "The profile vector is left out of the formula (deviation from SPEC 10.4, decided in 06-RESEARCH section 4)"
  - "Unknown task kinds fall to the second lane, where they are marked dead as before"
requirements-completed: []
completed: 2026-12-24
---

# Phase 6 Plan 03: Results That Learn From Saves and Skips Summary

**Saves and "not interested" skips now build a Rocchio vector that moves similar jobs up or down, and every save, skip or saved job can be undone in place.**

RANK-09 is implemented, but whether it improves results is not measured. That is 06-04.

## Commits

| Task | Commits |
|---|---|
| 1. Compute and recompute | `396718a` (tests), `de360c6` |
| 2. Scoring | `2653b9e` (tests), `dd943b4` |
| 3. Undo and Remove | `0680503` (tests), `a8ade9b`; accessibility record in the commit after it |

## Measured

The real worker process on a scratch database, with fake embeddings, on the development machine:

| Measure | Result |
|---|---|
| Save to stored vector, 3 runs | 30.72 s, 30.07 s, 30.13 s (30 s delay plus up to 2 s of polling) |
| Recompute with 99 examples | 25 ms |
| Worker exit after SIGTERM, both lanes idle | 0.53 s, exit code 0 |

## Two lanes on the small VM

- **Lease reaping:** each kind has one lane and a lane runs one task at a time. A test expires the lease of a running ingest task and shows it is not started a second time.
- **Shutdown:** the worker waits for both lanes. They stop in parallel, so the wait is the longer of the two tasks, as it was with one.
- **Connections:** a lane holds none while its handler runs. The pool limit is unchanged (5, plus 10 overflow).
- **Memory:** the feedback handler loads no embedding model and at most 100 vectors. Chat memory tasks can now run during an ingest, which was not possible before. Peak memory for that overlap was not measured.

## Checks

| Check | Result |
|---|---|
| Plan's backend tests | 67 passed |
| Full backend suite, 17 parts | 16 parts passed. One failure: the README quoted the old accessibility count. Fixed; that part then passed alone (121 passed). The full suite was not run again |
| ruff, format, pyright, OpenAPI check | Clean |
| Web lint, typecheck, format, generated client | Clean |
| Web unit tests | 267 passed |
| Playwright, full run before the restart | 306 passed |
| Playwright, feed and saved tests after the restart | 98 passed |

## Deviations from Plan

1. `enqueue_on` was used, as 06-00 says, so there is no `enqueue_in`.
2. `job-card.tsx` gained a `ref` prop, so focus can return to the card after Undo.
3. If a page is loading when a job is saved, that load is cancelled and restarted. Its result was based on the old list and would have brought the job back.
4. The list no longer refetches on reconnect, which would have reordered it and dropped the Undo row.
5. After a failed action, focus moves to Retry. Before, it was lost when the button was disabled.
6. Tests outside the plan's list changed: the migration head and task count assertions, and new `skipped` and `removed` states in the accessibility matrix. README and `docs/evals/accessibility.md` hold the new count.

## Known limits

- Undoing Remove saves the job again, so it moves to the top of the saved list on the next load.
- Finished feedback tasks stay in `tasks` until the account is deleted. Nothing prunes finished tasks of any kind today.
- After a change of embedding model, the old vector is ignored until the user's next save or skip.
- The chat page has no Undo; the plan covered only the feed and saved pages.

## Not proven

- That the vector improves results for real users or with real embeddings (tests use synthetic vectors).
- The delay on the production VM while an ingest is running. A test shows a waiting ingest does not block feedback, but not one that keeps the CPU busy.
- What a screen reader says. Tests check the status text and focus only.

## Self-Check: PASSED
