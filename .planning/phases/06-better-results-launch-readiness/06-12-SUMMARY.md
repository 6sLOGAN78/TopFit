---
phase: 06-better-results-launch-readiness
plan: "12"
subsystem: launch
requires:
  - phase: 06-11
    provides: "About and privacy pages"
provides:
  - "Phase 6 live on production, with Hacker News jobs and nightly encrypted backups"
  - "docs/evals/phase-06-launch.md: evidence for every live check"
requirements-completed: [ING-03, ING-10, SRCH-08, RANK-09, RANK-10, UI-10, UI-11, UI-15, SEC-08, OPS-07, OPS-08]
completed: 2026-12-24
---

# Phase 6 Plan 12: Launch Summary

**Phase 6 is live. A real production backup was restored before the deploy, and the server now backs itself up every night.**

Evidence: [phase-06-launch.md](../../../docs/evals/phase-06-launch.md).

## Deviations

- **Load test on production hardware skipped**, with the owner's approval. OPS-09 stays open: the laptop numbers pass, but nothing was measured on the real server size.
- **First backup uploaded by hand**, because the server had no token yet. The server makes and uploads them itself since 10:57 UTC.
- **Hacker News labels fixed after launch** (`4798581`): "Remote" and regions leaked from one job of a comment to another. 13 office or hybrid jobs abroad are hidden and 16 got a different region label.

## Known limits

- The shared region rules do not know "Americas" and read "CET overlap" as Europe only.
- The backup token on the server can also delete backups (accepted; steps in the runbook).
- 5 merged duplicates are flagged and nobody has reviewed them.
- On a laptop, searches while an import writes jobs still miss the 300 ms target (669 ms at 3,000 jobs, 5,079 ms at 46,000).
