---
phase: 06-better-results-launch-readiness
plan: "07"
subsystem: analytics
tags: [impressions, ctr, privacy, rate-limit]
requires:
  - phase: 06-03
    provides: "Removed jobs stay in the cache marked gone"
  - phase: 06-05
    provides: "LoadMore states"
  - phase: 06-06
    provides: "jobPath and the JobCard searchLogId prop"
provides:
  - "job_impressions (0016), POST /api/interactions/impressions, CTR_AT_10_SQL"
  - "Search and feed cards link to /jobs/ID?from=LOG, which opens the stored match breakdown"
  - "trackingClient: requests whose refusal cannot end the session"
affects: [06-10, 06-11, 06-12]
tech-stack:
  added: []
  patterns:
    - "Tracking goes through its own API client, with keepalive, and every failure is dropped"
    - "Lock the user before the search log, as erase() does"
key-files:
  created:
    - backend/migrations/versions/0016_job_impressions.py
    - backend/ranker/services/impressions.py
    - backend/tests/test_impressions.py
    - web/src/lib/impressions.ts
    - web/src/lib/impressions.test.ts
  modified:
    - backend/ranker/services/interactions.py
    - backend/ranker/services/erasure.py
    - backend/ranker/worker/scheduler.py
    - backend/ranker/search/ratelimit.py
    - backend/ranker/api/interactions.py
    - web/src/lib/session.ts
    - web/src/components/search/job-card.tsx
    - web/src/components/search/results-list.tsx
    - web/src/components/feed/job-list.tsx
    - web/src/components/jobs/job-page.tsx
    - web/e2e/a11y.spec.ts
    - web/e2e/fixtures/api-mocks.ts
key-decisions:
  - "A repeated open of the same job in the same search is not stored again"
  - "Opens are deleted after 90 days, because their link to the search is lost when its log is pruned"
requirements-completed: []
completed: 2026-12-24
---

# Phase 6 Plan 07: Seen and Opened Jobs Summary

**Search and the feed record which jobs a user saw for a second and which they opened, once per search, and one tested query turns that into CTR@10.**

UI-15 is built. The orchestrator marks requirements.

## Commits

| Task | Commits |
|---|---|
| 1. Table, endpoint, CTR query | `c967784` (failing tests), `7392ae1` |
| 2. Tracking in the browser | `aa356f3` |
| Accessibility record and README count | `73df2bd` |

## What is stored, and for how long (for the privacy page, 06-11)

| Data | Exactly these fields | Deleted |
|---|---|---|
| A job seen in a list (`job_impressions`) | search ID, job ID, user ID, position in the list, time | With the search log: by a daily cleanup once the log is 90 days old |
| A job page or original posting opened from a list or job page (`interactions`, `click` and `apply_click`) | row ID, search ID, job ID, user ID, position, which of the two, time. `reason` is always empty | By the same daily cleanup, 90 days after the open |
| Limit counter (`rate_limit_counters`) | `imp:u:` and the user ID, the hour, a count | By the same daily cleanup after 2 days |

- Deleting all data removes all three at once. Database backups made earlier keep their own retention (06-09).
- No query text, URL, user agent, referrer or IP address is stored with these events. The search log itself holds the query text, as before.
- The search ID now appears in the job page's address (`?from=`). It shows the ranking only to the user who owns the search.
- Not recorded: saved jobs, chat cards, and searches made without a session.

## Rules the server applies

- The log must be the sender's and hold every job. Otherwise the answer is the same 404 as for an unknown log, and nothing of the batch is stored.
- Positions come from `ranked_ids`. The impressions endpoint refuses a position; for opens, an older client's position may only agree.
- 1 to 50 jobs per batch and 120 batches per user and hour (`RATE_LIMIT_IMPRESSIONS_PER_HOUR`), then 429 with `Retry-After`.

## Every list

| List | Passes its log | Evidence |
|---|---|---|
| Search | Yes | Unit test and browser test |
| Feed | Yes | Unit test and browser test |
| Saved | No, it has none | Unit test; the browser mock reports any tracking there |
| Chat | No, out of scope | The browser mock reports any tracking there |

## Checks

| Check | Result |
|---|---|
| Full backend suite, 17 parts, 127 files, once | All exit codes 0 |
| ruff, format, pyright, OpenAPI check, one Alembic head | Clean |
| Migration 0016 up, down and up on an empty database | Passed |
| Web lint, typecheck, format, generated client, production build | Clean |
| Web unit tests | 305 passed |
| Playwright, full matrix, 2 workers, on `aa356f3` | 434 of 434 (was 394) |

The browser tests cover the three states 06-05 asked for (expired search, expired feed, failed page: 36 tests) and tracking with the real IntersectionObserver (4 tests).

**Fault check:** with tracking on the normal API client, a refused request ended the session, emptied the page and stopped the link. Both "refused" browser tests caught it. This is why `trackingClient` exists.

## Deviations from Plan

1. A repeated open is not stored again (requested by the orchestrator). The CTR query still counts distinct pairs.
2. `prune_search_state` in `worker/scheduler.py` now deletes opens after 90 days. The plan covers only impressions with T-06-07-04; opens would otherwise stay until the account is deleted.
3. `session.ts` gained `trackingClient`. The plan said to use the generated client; it is the same generated code without the handler that ends a refused session.
4. The limit is a setting with a line in `.env.example`, not a constant.
5. The limiter is per user, as the plan says, not per IP hash like the job page's.
6. Task 2 has its tests and code in one commit. The tests were not run before the code existed.

## Known limits

- An open within the first second counts as an open but not as a view, so CTR@10 is slightly too high and could pass 1 on very little data. The query follows the definition in 06-RESEARCH section 8.
- "Open in new tab" from the right-click menu cannot be detected.
- "Also listed on" links on the job page are not recorded.
- A card taller than two screens can never be half visible, so it is never counted.
- Users can distort their own numbers.
- Accounts do not exist yet, only guests, so there is no guest-to-account merge to test. Whoever adds one must move `job_impressions.user_id` with `search_logs.user_id`.

## Not proven

- The browser against the real API. The API is tested with a real database, and the browser with a typed mock.
- That a request sent while the page closes arrives. Tests check that `keepalive` is set and that a hidden page sends its batch, not a real tab being closed.
- Other browsers. Only Chromium was run.

## Self-Check: PASSED
