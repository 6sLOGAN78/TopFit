---
phase: 06-better-results-launch-readiness
plan: "11"
subsystem: web
tags: [privacy, about, transparency, retention, ci]
requires:
  - phase: 06-09
    provides: "Backup retention and its exception"
  - phase: 06-10
    provides: "docs/operations/retention.md"
provides:
  - "/about and /privacy, linked in the footer of every page"
  - "web/src/content/site-facts.json: every number and list that the pages show, with flags for backups and Hacker News"
  - "backend/tests/test_site_facts.py: fails when the facts and the code disagree"
  - "docs/privacy-evidence.md: where each claim comes from"
affects: [06-12]
tech-stack:
  added: []
  patterns:
    - "Public claims read a facts file that a backend test compares with the code"
key-files:
  created:
    - web/src/content/site-facts.json
    - web/src/app/about/page.tsx
    - web/src/app/privacy/page.tsx
    - web/src/components/info/info-page.tsx
    - web/src/components/info/info-pages.test.tsx
    - backend/tests/test_site_facts.py
    - docs/privacy-evidence.md
  modified:
    - web/src/app/layout.tsx
    - web/e2e/a11y.spec.ts
    - web/e2e/fixtures/api-mocks.ts
    - docs/runbook.md
    - docs/operations/retention.md
    - deploy/restore-drill.sh
key-decisions:
  - "Backups and Hacker News have a flag each. The flag is deployed before the feature is switched on"
  - "Gaps in the product are stated on the page, not worded around"
requirements-completed: []
completed: 2026-12-24
---

# Phase 6 Plan 11: About and Privacy Pages Summary

**Both pages are built from one facts file, and a test fails when a retention period, user table, model call, source or ranking weight changes without it.**

UI-11 is built but not deployed. The orchestrator marks requirements.

## Commits

| Task | Commits |
|---|---|
| 1. Facts, evidence and drift test | `c5ade50` (failing test), `099f01c` |
| 2. Pages | `4d86b08` |
| Accessibility record, README and this summary | the commit after them |

## Contradictions found

| Finding | On the page now | Open |
|---|---|---|
| Chats cannot be deleted one by one. The API can, but no button exists. `retention.md` said users could | Says there is no button yet | Add a button, or accept |
| When the API is down, Caddy logs the visitor's address and the full link with the search words. Shown with a local Caddy of the same version | Says so | Filter these fields in `deploy/Caddyfile`, or accept |
| Search words go to OpenRouter without the request for providers that do not collect text. Resumes and chat have it | Says so | Mark the call private, or accept |
| The delete dialog says "permanently removes". Once backups run, a copy stays for up to 31 days. It also does not name chats and memories | The page is right | Change the dialog **before backups start** |
| A drill copy could be kept 30 days after download, so up to 60 days after the backup | - | Fixed in the runbook, `retention.md` and the drill's message |
| Internshala is enabled but refuses the server, so it gives no jobs (last recheck 2026-12-11) | Says so | Recheck in 06-12 |

None of them breaks a promise that users see today. The first four affect user data, so the owner should decide on them, together with the known gap of guests who never return.

## When a feature is switched on

Set the flag and `lastUpdated` in `site-facts.json`, deploy, and only then switch the feature on. No text needs editing.

| Feature | Flag |
|---|---|
| Backups | `features.backups: true` |
| Hacker News | `features.hackerNews: true` |
| Internshala answers again | remove it from `blockedSources` |

## Checks

| Check | Result |
|---|---|
| `test_site_facts.py` | 12 passed. Five deliberate changes (log retention, diversity, a user table, a model call, backup retention) each made it fail |
| Full backend suite, 17 parts, 129 files, once | All exit codes 0 |
| ruff, format, pyright | Clean |
| Web unit tests | 317 passed |
| Web typecheck, lint, format, production build | Clean |
| Playwright, full matrix, 2 workers | **459 of 460.** "views and opens, search, refused" timed out: the local server took 4.97 s to answer one page request, against a 5 s limit. Cause not known. It then passed 15 of 15 on the same build |
| Screenshots at 360 and 1280 px, light and dark | Looked at. Nothing to fix |

## Deviations from Plan

1. `info-page.tsx` holds the shared layout. The plan did not list it.
2. The backup wording from the plan is there, after "We do not make backups yet" while the flag is off.
3. The runbook, `retention.md` and the drill's message changed (see above).
4. `test_site_facts.py` also checks that no table in the migrations is left out, the log size limit and the closing rules.
5. The page components and their unit tests were written together, so there is no failing-test commit for Task 2.
6. The footer now says "public job boards" instead of "public job-board APIs", because Internshala is not an API.

## Not proven

- Anything on production: the provider, `HN_ENABLED`, the region, the log limit and the Sentry settings. 06-12 rechecks them.
- What OpenRouter and the companies behind it keep. The page only says what we ask for.
- Claims marked "code read" in the evidence file. No test watches them.
- The page text has not been read by a lawyer.

## Self-Check: PASSED

## After the merge (orchestrator)

Three findings were fixed on main instead of only disclosed: search words now carry the "do not collect" request (not for Jev, and the page says so), Caddy's error log leaves out the address, query and headers, and the delete dialog lists chats and memories and no longer says "permanently". Still open for the owner: no button to delete one chat, and no end date for inactive guests.
