---
phase: 04-profiles-ranking-personalised-feed
plan: "12"
subsystem: web
requires: [04-07, 04-08, 04-11]
provides: [Personalised feed, Saved jobs, Save and Skip feedback]
requirements-completed: [UI-03, UI-08, RANK-05, RANK-06, RANK-08]
completed: 2026-12-22
---

# Phase 4 Plan 12 Summary

Commit 6352df2 adds For you and Saved to the header, retains the last search in the current tab and reuses JobCard for both lists. Private queries include the owner and drop inactive results immediately. Each list uses the generated API client with its own cursor type. Closed postings omit Open. Only HTTP and HTTPS posting links can open in an isolated tab.

Save and confirmed Skip send job ID, position and search log ID. The five skip reasons use a keyboard-accessible sheet. Successful writes refresh both lists, announce the result and move focus. Failures keep the item available for retry.

## Verification

Nine DOM tests passed via `npx vitest run components/feed/job-list.test.tsx --passWithNoTests=false`. Direct Vitest invocation avoids duplicating the npm script's passWithNoTests flag. Route type generation, TypeScript and focused ESLint passed. DOM tests simulate server responses including reordered results for two skip reasons. Actual ranking effects belong to the backend feedback tests. Full build, responsive browser checks and deployed guest verification are tracked under 04-13.
