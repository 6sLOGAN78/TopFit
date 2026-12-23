---
phase: 06-better-results-launch-readiness
plan: "05"
subsystem: search
tags: [pagination, cursor, accessibility, company-limit]
requires:
  - phase: 06-03
    provides: "Removed jobs stay in the query cache marked gone, with one Undo row"
  - phase: 06-04
    provides: "MMR before the company cap; ranked_ids hold the final order"
provides:
  - "Tests that pin the cursor contract on guest search, personal search and the feed"
  - "_cursor_page passes over slices with no open job"
  - "LoadMore: one list footer for search, feed and saved, with Retry and Refresh results"
  - "The company limit holds after avoided jobs move last"
affects: [06-06, 06-07, 06-11]
tech-stack:
  added: []
  patterns:
    - "One button takes the load, retry and refresh roles, so keyboard focus stays on it"
key-files:
  created:
    - web/src/components/search/load-more.tsx
  modified:
    - backend/ranker/search/service.py
    - backend/tests/test_search_cursor.py
    - backend/tests/test_mmr.py
    - web/src/components/search/results-list.tsx
    - web/src/components/search/results-list.test.tsx
    - web/src/components/feed/job-list.tsx
    - web/src/components/feed/job-list.test.tsx
key-decisions:
  - "Avoided jobs stay last even when too few other companies are left to keep the company limit"
requirements-completed: []
completed: 2026-12-24
---

# Phase 6 Plan 05: Reliable "Load More" Summary

**Tests now prove that later pages are slices of one stored ranking, a page with no open jobs moves on to the next one, and an expired list keeps its cards and refreshes with one click.**

SRCH-08 can close. The orchestrator marks requirements.

## Commits

| Task | Commits |
|---|---|
| 1. Contract and empty pages | `5fb6a8d` (tests), `8c9c7a5` |
| Company limit (extra check) | `5fb6a8d` (test), `1755684` |
| 2. Expired list | `e54dde2` (tests and code) |

## What already held

39 cursor test cases are new. 31 passed before the service change:

| Behaviour | Before |
|---|---|
| New jobs, ranking weights, MMR lambda, a new duplicate or a new feedback vector between pages | Passed |
| The model is called on page 1 only | Passed |
| A closed, saved or skipped job leaves a gap and shifts nothing | Passed |
| Company limit in positions 1 to 10 of the stored order | Passed |
| Wrong owner or surface, edited profile, 25 hours, deleted log: 422 | Passed |
| Lists end at 100 for guests and 50 with a profile | Passed |
| A slice with no open job moves on (8 cases) | **Failed, fixed** |

Each "between pages" case also checks that a fresh search gives another order, so the change is real. All 10 new web cases failed before the web change.

## The company limit gap from 06-04 is real

Without a profile, `search()` moved avoided jobs last after the company cap. In the test, four jobs of one company reached the top 10. The cap now runs again on the jobs that are not avoided, and avoided jobs follow. One limit remains: if too few other companies are left to fill the top 10, a company can still appear more than twice there, because avoided jobs must stay last.

## Checks

| Check | Result |
|---|---|
| Plan's backend tests | 47 passed |
| Full backend suite, 17 parts, once | 16 parts passed. One failure under load: `test_fifty_items_take_under_five_milliseconds` took 5.26 ms. Its file then passed alone 3 times out of 3 (17 tests). `rank.py` is unchanged |
| ruff, format, pyright, OpenAPI check | Clean |
| Web lint, typecheck, format, generated client | Clean |
| Web unit tests | 277 passed |
| Playwright, search, feed and saved, 2 workers | 158 passed |

## Deviations from Plan

1. The list footer is a new shared file, `load-more.tsx`, instead of the same code in both lists.
2. The company limit fix and its test in `test_mmr.py` are outside the plan. The orchestrator asked for them.
3. The feed and saved lists now announce the number of jobs loaded. Before, they announced nothing.
4. In the feed and saved lists a failed page now says "Couldn't load more jobs" with Retry. "Couldn't load jobs" with Try again is kept for the first page.
5. The first commit holds the failing tests of Task 1. Task 2 has its tests and code in one commit.

## Known limits

- Refresh clears the old cards at once. If the refresh fails, the page shows the usual error with a retry, not the old cards.
- "Refresh results" waits while a save or skip is on its way, so the job cannot come back.
- When the last page arrives, the button disappears and keyboard focus goes with it, as before.

## Not proven

- The expired state in a real browser, including contrast and width. The Playwright run covers these pages but not this state. Worth adding to the accessibility matrix: feed with an expired list, search with an expired list, and a failed page.
- What a screen reader says. Tests check the status text and focus only.

## Self-Check: PASSED
