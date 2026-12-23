---
phase: 06-better-results-launch-readiness
plan: "10"
subsystem: operations
tags: [retention, load-test, performance, ops]
requires:
  - phase: 06-07
    provides: "job_impressions and the 90-day deletion of opened jobs"
  - phase: 06-04
    provides: "The final ranking: MMR and the feedback vector on"
provides:
  - "ranker logs-report, and a 1 GiB size guard for search_logs in the daily prune"
  - "Finished tasks are deleted after 30 days"
  - "docs/operations/retention.md: the retention of every table, for /privacy"
  - "bench/local.sh run A|B|C 3k|46k DIR, the same on a laptop and on a separate VM"
  - "docs/evals/load-test.md with six local runs"
affects: [06-11, 06-12]
tech-stack:
  added: []
  patterns:
    - "A size guard adds up live rows, because a delete does not shrink the files"
    - "The rule that makes a run invalid is in the script, set before the first run"
key-files:
  created:
    - backend/ranker/services/log_budget.py
    - backend/tests/test_log_budget.py
    - bench/churn.py
    - bench/seed_profile.py
    - docs/evals/load-test.md
    - docs/operations/retention.md
  modified:
    - backend/ranker/cli.py
    - backend/ranker/worker/scheduler.py
    - backend/tests/test_scheduler_jobs.py
    - backend/tests/test_search_logs.py
    - bench/search.js
    - bench/local.sh
    - bench/compose.bench.yaml
    - bench/README.md
  deleted:
    - bench/compose.local.yaml
key-decisions:
  - "Size guard added: one address making only personal searches would pass 5 GiB in 90 days"
  - "Five of six local runs missed the target. Nothing was tuned or repeated"
requirements-completed: []
completed: 2026-12-24
---

# Phase 6 Plan 10: Log Budget and Load Test Summary

**Search logs now stay within 1 GiB. In the local rehearsal, steady guest search meets the target with 3,000 jobs and misses it with 46,000. Search with a profile, and search during ingest, miss at both sizes.**

OPS-08 is built. **OPS-09 stays open**: it is judged on B2ls_v2 hardware in 06-12, and the rehearsal says that a miss there is likely.

## Commits

| Task | Commits |
|---|---|
| 1. Log budget | `08a74cd` and `52809d8` (failing tests), `e792b3b`, `0b1f5a5`, `1751911` |
| 2. Load test | `b9bd13f`, `f142e00`, `5d4fbbd` |

## Log budget

| | Guest row | Personal row | Limit |
|---|---:|---:|---:|
| Bytes on disk (large sample, 3,000 jobs) | 2,949 | 11,851 | |
| 90 days at 1,000 searches a day | 0.25 GiB | 0.99 GiB | 1 GiB |
| 90 days of one address at 300 an hour | 1.78 GiB | **7.15 GiB** | 5 GiB |

The second limit is passed in every sample, so the written rule asks for a guard. The guard deletes the oldest logs first, never the last 7 days, and warns when that floor stops it.

## Load test

20 requests a second for 5 minutes, p95 limit 300 ms, code `0b1f5a5`.

| Scenario | Jobs | p50 ms | p95 ms | p99 ms | Failed | Not sent | Result |
|---|---:|---:|---:|---:|---:|---:|---|
| A steady | 3,000 | 69 | 152 | 288 | 0 | 0 | Pass |
| C profile | 3,000 | 2,807 | 6,892 | 9,124 | 0 | 82 | Miss |
| B writes | 3,000 | 85 | 11,802 | 16,230 | 0 | 996 | Miss |
| B, write window only | 3,000 | 7,994 | 15,429 | 19,613 | | | Miss |
| A steady | 46,000 | 112 | 398 | 660 | 0 | 0 | Miss |
| C profile | 46,000 | 6,224 | 11,830 | 15,099 | 0 | 1,575 | Miss |
| B writes | 46,000 | 20,442 | 32,592 | 39,272 | 2 | 4,315 | Miss |
| B, write window only | 46,000 | 27,799 | 38,241 | 44,604 | | | Miss |

All six runs were valid (other work 0.18 to 0.97 CPUs, limit 1.6). Nine attempts did not start, because the laptop was busy.

## Checks

| Check | Result |
|---|---|
| Both verify commands of the plan | Pass |
| ruff, format, pyright | Clean |
| Full backend suite, 17 parts, 128 files, once, after the runs | All exit codes 0; 2,289 passed, 8 skipped |

The skipped tests need the backup rehearsal image (7) or a live run (1).

## For 06-11 (privacy page)

- **Data of guests who never come back has no end date.** After 30 days nobody can open or delete it, but profile, resume text, saves and chat stay. No code deletes inactive guests.
- "Delete my data" does not reach `llm_enrichment_cache`. It holds model answers under a hash of search words, with no owner.
- Expired `sessions` and `rerank_cache` rows stay until "Delete my data".

## For 06-12

- **Decide before spending on the VM run.** A at 46,000, B and C missed on a CPU that is much faster than the target. Production has about 3,000 jobs, so B and C matter now. Options are in docs/evals/load-test.md; the first is to keep the old index in use while a new one is built.
- **Option (b), the production VM, does not fit.** The bench needs about 2.5 GB of RAM next to the live stack, on a 4 GB machine. Use option (a).
- Read the real length of ingest runs from `ingest_runs`. The estimate of 40 slow minutes a day assumes 2 minutes per run.
- Run `ranker logs-report` on production to check the row sizes.

## Deviations from Plan

1. `bench/compose.local.yaml` is gone. `compose.bench.yaml` has a standalone profile, so the rehearsal uses the same file as the VM.
2. Order A, C, B instead of A, B, C, so that the dead rows of B do not slow C.
3. `search.js` accepts only `http://127.0.0.1` and `http://localhost`. The plan asked to refuse https and the public host.
4. The bench logs at INFO, like production, to report the rebuild time. The Phase 3 bench logged warnings only.
5. `seed_profile.py` can also make the 200 guest and 200 personal searches of Task 1.
6. The first report of the validity line went to a stray file because of a quoting bug. Fixed before the first measured run.

## Not proven

- Anything on B2ls_v2, including CPU credits.
- Why A at 46,000 is slower than in Phase 3 (398 against 56 ms). MMR, other changes and the log level were not separated.
- Latency during ingest at real traffic, which is far below 20 a second.
- Row sizes with real jobs and queries.
- `bench/local.sh` on a real VM. It ran from a copy that held only the bench folder, with k6 on the API's CPUs.

## Self-Check: PASSED
