---
phase: 06-better-results-launch-readiness
plan: "06"
subsystem: ui
tags: [job-page, explanations, privacy, untrusted-text, accessibility]
requires:
  - phase: 06-03
    provides: "Feedback vector in the ranking context, JobCard ref prop"
provides:
  - "GET /api/jobs/{job_id}, with optional search_log_id"
  - "The /jobs/[id] page and its match breakdown"
  - "JobCard searchLogId prop, jobPath, and shared JobTags and JobSourceLine"
affects: [06-07, 06-11]
tech-stack:
  added: []
  patterns:
    - "A log ID the caller does not own gives the same answer as no ID"
    - "Third-party text is one text node; only stored http(s) URLs become links"
key-files:
  created:
    - backend/ranker/api/jobs.py
    - backend/tests/test_job_page_api.py
    - web/src/app/jobs/[id]/page.tsx
    - web/src/components/jobs/job-page.tsx
    - web/src/components/jobs/match-breakdown.tsx
    - web/src/components/jobs/job-page.test.tsx
  modified:
    - backend/ranker/services/job_details.py
    - backend/ranker/api/__init__.py
    - docs/openapi.json
    - web/src/lib/api
    - web/src/components/search/job-card.tsx
    - web/e2e/a11y.spec.ts
    - web/e2e/fixtures/api-mocks.ts
key-decisions:
  - "A closed job is not scored against the profile; it only shows a breakdown stored in the user's own search"
  - "Sources are matched by dedupe_key, so a closed listing still points to the open ones"
  - "Role joins the omitted list when it could not be compared, because ranking then uses a neutral guess"
requirements-completed: []
completed: 2026-12-24
---

# Phase 6 Plan 06: Job Page Summary

**Every job has a page with its full text, its sources, and either the stored contributions from the user's own search or a seven-part comparison with their profile.**

UI-10 is built. Until 06-07 passes the search log to the lists, a card links to `/jobs/ID` only, so a user reaches the profile comparison and not the stored ranking.

## Commits

| Task | Commits |
|---|---|
| 1. Endpoint | `c5060ce` (failing tests), `1f3a7f1` |
| 2. Page and card links | `4dcaf67` |
| Accessibility record and README count | `9b7e583` |

## Checks

| Check | Result |
|---|---|
| Plan's backend tests | 31 passed |
| Full backend suite, 17 parts, 123 files | All exit codes 0 |
| ruff, format, pyright, OpenAPI check, generated client | Clean |
| Web lint, typecheck, format, production build | Clean |
| Web unit tests | 276 passed |
| Playwright, first full run | 393 of 394. `/jobs closed 1280 dark` failed with `ERR_NETWORK_CHANGED` |
| Playwright, second full run, on `4dcaf67` | 394 of 394 |

The network error fits other agents starting containers on this machine, but the cause was not confirmed. The same test passed in an earlier run of the new route and in the second full run.

## Threats

| Threat | Mitigation | Evidence |
|---|---|---|
| T-06-06-01 stored XSS | Description and title are text nodes; no `dangerouslySetInnerHTML` | Unit test and browser test with a script, an `onerror` image and a markdown link |
| T-06-06-02 another user's ranking | The query filters on `user_id` and `ranked_ids` | Without a session, with a new guest and with another profile, a foreign ID gives the same body as a random or absent one |
| T-06-06-03 misleading text or links | Control and bidi characters removed from description, title and company; http(s) links only, `noopener noreferrer` | Backend and unit tests |

## Deviations from Plan

1. The plan does not say what a closed job shows without a log. It shows no breakdown and no "Create a profile" link.
2. Title and company are cleaned too, not only the description.
3. A save from the page carries the log ID only when the API accepted it. Otherwise the save would be refused with 404.
4. Card title links do not prefetch, because a list has 20 or more.
5. `chat.test.tsx` changed: a card title is now a link with the same name as a reference in the transcript, so three queries look in the transcript only.
6. The browser tests ignore the browser's own log line for the 404 and 503 that two `/jobs` states receive.
7. The page's unit tests were written after the component, not before it. The endpoint tests were written first and failed first.

## Fixed after looking at screenshots

- The outline button on closed jobs had no border in the light theme.
- "May be stale" was shown next to "This job is closed".

## Known limits

- No list passes `searchLogId` yet (06-07).
- The page does not know whether a job is already saved, so it offers Save again. Saving twice changes nothing.
- The endpoint has no rate limit. With a profile, each view embeds the user's role names.
- The browser tab says "Job details" for every job.
- Not caused by this plan and left alone: "Search all jobs" on the feed has the same missing border in the light theme (`job-list.tsx`).

## Not proven

- The page against the real API in a browser. The API is tested with a real database, and the page with a typed mock.
- Speed on the production VM.
- What a screen reader says.

## Self-Check: PASSED
