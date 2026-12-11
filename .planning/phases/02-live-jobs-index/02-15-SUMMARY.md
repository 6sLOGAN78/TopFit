---
phase: 02-live-jobs-index
plan: 15
status: complete
completed: 2026-12-11
requirements: [ING-12, SRCH-01]
---

# 02-15 Summary: production go-live of the jobs index

## Outcome
**ING-12 met.** The production index holds 2927 active, canonical, embedded jobs against the target of 1500 (ADR 0001).

## Timeline
- **Task 1:** server secrets in place. Done 2026-11-22. Prod later moved to an Azure VM at 52.140.122.107.
- **Task 2:** backfill and first measurement on 2026-11-22: 1838 jobs, status pending-backfill.
- **Task 3:**
  - Owner reviewed 20 eval labels ("labels-ok", 2026-11-23).
  - Recheck after two weeks of scheduled runs on 2026-12-11. Verdict met, recorded in `docs/decisions/0001-sources.md`, section "Production recheck (2026-12-11)".

## Evidence (2026-12-11)
- **Health:** readyz ok, alembic 0007 head.
- **Scheduler:** one scheduler leader. A second lock event came after one worker restart on 12-04.
- **Scheduled runs:** 2 per source in 24 h for all eight enabled sources. All finished their morning read by 23:31 UTC, inside the 01:00 limit.
- **Active jobs per source:**
  - arbeitnow 1263, greenhouse 665, ashby 418, jobicy 373, remoteok 131, lever 72, remotive 5, internshala 0
  - 1664 without Arbeitnow, still above target
- **Other counters:** Adzuna 0 calls. Enrichment ran 6531 tasks for $0.50 this month.
- **Ingestion eval:** 20/78 labels reviewed, no corrections. in_scope accuracy 0.91 (n 70).

## Follow-ups (logged in ADR 0001)
1. **Arbeitnow 429s.** Pagination hits 429 in most runs, so runs end partial and stale jobs expire late. Fix: slow paging or honour retry-after.
2. **Internshala** still serves a bot challenge. Plan 02-21 covers retrying it under the relaxed policy, without bypassing the challenge.
3. **Worker memory** is at its 1 GiB limit, with one restart on 12-04. Fix: raise `mem_limit` or find the retained memory.
4. **Plans 02-19, 02-20 and 02-21** (more adapters) are written and not executed.

## Files
- `docs/decisions/0001-sources.md`: recheck section and final ING-12 line.
- `docs/evals/ingest-normalisation.md`: review count 20/78.
