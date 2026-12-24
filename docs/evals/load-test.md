# Load test (OPS-09)

**Target:** search p95 under 300 ms and under 1% failures at 20 requests a second for 5 minutes.

**Verdict: open.** OPS-09 is judged by scenario A at both sizes on production hardware (Azure B2ls_v2), and that run was skipped on 2026-12-24, because it needs a paid temporary VM. In the rehearsal on a laptop, guest search and search with a profile now **pass at both sizes**. Search while jobs are written still **misses at both sizes**, but by much less than before.

## After the speed fix (2026-12-24)

Same laptop, data, script and limits as the first runs below. One run each.

| Scenario | Jobs | p95 before | p95 after | p50 / p99 after | Failed | Not sent | Result |
|---|---:|---:|---:|---:|---:|---:|---|
| A: guest search | 3,000 | 152 ms | **35 ms** | 29 / 41 | 0 of 6,000 | 0 | Pass |
| A: guest search | 46,000 | 398 ms | **40 ms** | 33 / 46 | 0 of 6,000 | 0 | Pass |
| C: with a profile | 3,000 | 6,892 ms | **57 ms** | 37 / 91 | 0 of 6,001 | 0 | Pass |
| C: with a profile | 46,000 | 11,830 ms | **147 ms** | 55 / 239 | 0 of 6,001 | 0 | Pass |
| B: while jobs are written | 3,000 | 11,802 ms | **669 ms** | 32 / 1,370 | 0 of 5,999 | 2 | **Miss** |
| B: while jobs are written | 46,000 | 32,592 ms | **5,079 ms** | 51 / 8,212 | 0 of 5,905 | 95 | **Miss** |

Scenario B split by time:

| Jobs | Window | p50 ms | p95 before | p95 after |
|---:|---|---:|---:|---:|
| 3,000 | While writing (first 2 minutes) | 94 | 15,429 | **896** |
| 3,000 | The next 30 seconds | 30 | 7,575 | 37 |
| 3,000 | The rest | 29 | 118 | 35 |
| 46,000 | While writing (first 2 minutes) | 2,081 | 38,241 | **6,963** |
| 46,000 | The next 30 seconds | 37 | 34,106 | 5,093 |
| 46,000 | The rest | 34 | 24,908 | 127 |

### What changed

1. **One thread for FastEmbed and for OpenBLAS (NumPy).** Their idle helper threads kept spinning on the two shared CPUs. One search at a time used 110 ms of CPU for a guest and 141 ms with a profile. With one thread each it used 21 and 33 ms. Ranking code did not change, and the frozen ranking score is the same.
2. **The old index stays in use until the new one is ready**, for at most 5 minutes (`SEARCH_INDEX_MAX_STALE_S`). PostgreSQL still checks every result, so closed jobs cannot appear. New and edited jobs can be missing until the rebuild.

### Why B still misses

The index is still rebuilt during the writes, on the same two CPUs as the searches and the embedding. With 3,000 jobs that was 6 rebuilds of 5 to 6 seconds. With 46,000 it was one of 123 seconds. Rebuilding only after the writes stop, or in another process, is the next option. It was not started: production has about 3,000 jobs and far less traffic than 20 requests a second.

### Runs

| Run (UTC, 2026-12-24) | k6 exit | API CPU, memory | Database CPU, memory | Other work |
|---|---|---|---|---|
| A-3k-7, 06:12 | 0, pass | 53%, 347 MiB | 13%, 199 MiB | 0.41, valid |
| C-3k-1, 06:18 | 0, pass | 70%, 341 MiB | 18%, 205 MiB | 0.66, valid |
| B-3k-1, 06:25 | 99, miss | 61%, 396 MiB | 18%, 271 MiB | 0.25, valid |
| A-46k-1, 06:32 | 0, pass | 59%, 478 MiB | 15%, 212 MiB | 0.20, valid |
| C-46k-1, 06:38 | 0, pass | 97%, 456 MiB | 23%, 217 MiB | 0.44, valid |
| B-46k-1, 06:45 | 99, miss | 76%, 682 MiB | 22%, 321 MiB | 0.19, valid |

Code `93c4d66`. A-3k-1 to 6 were not measured, because other work was using the laptop. The writer wrote 15 and 14 batches, against 14 and 7 before, so B had more writes than the first time. Raw output: `.planning/phases/06-better-results-launch-readiness/bench-after/`.

# First runs (2026-12-23), before the fix

Everything from here to "Method" describes the code before the fix.

## Scenario A: guest search, nothing else running

This table decides OPS-09.

| Where | Jobs | p50 ms | p95 ms | p99 ms | Failed | Not sent | Result |
|---|---:|---:|---:|---:|---:|---:|---|
| Laptop (rehearsal) | 3,000 | 69 | **152** | 288 | 0 of 6,000 | 0 | Pass |
| Laptop (rehearsal) | 46,000 | 112 | **398** | 660 | 0 of 6,001 | 0 | **Miss** |
| B2ls_v2 | 3,000 | not run | | | | | |
| B2ls_v2 | 46,000 | not run | | | | | |

"Not sent" counts requests that k6 had to drop because 100 earlier ones were still waiting. They are not in the percentiles, so the real picture is worse than the percentiles where this number is above 0.

**There is almost no headroom.** The API used 185% of its 200% CPU at both sizes. In Phase 3 the same laptop measured a p95 of 56 ms at 144% CPU with 46,000 jobs. Diversity (MMR), the vectors it needs for every guest search, and other changes came after that. This bench also logs at INFO, like production, while the old one logged only warnings. Which of these costs how much was not measured. **Later finding:** most of it was idle threads, see [What changed](#what-changed).

## Scenario C: search with a profile

Personal ranking with a feedback vector, all requests from one synthetic user.

| Where | Jobs | p50 ms | p95 ms | p99 ms | Failed | Not sent | Result |
|---|---:|---:|---:|---:|---:|---:|---|
| Laptop (rehearsal) | 3,000 | 2,807 | **6,892** | 9,124 | 0 of 5,919 | 82 | **Miss** |
| Laptop (rehearsal) | 46,000 | 6,224 | **11,830** | 15,099 | 0 of 4,426 | 1,575 | **Miss** |
| B2ls_v2 | both | not run | | | | | |

These are waiting times, not the cost of one search. At 1 request a second the p50 was 60 ms (3,000 jobs) and 74 ms (46,000). The API cannot serve 20 a second, so requests pile up: it finished 19.5 a second with 3,000 jobs and 14.5 with 46,000.

## Scenario B: guest search while jobs are written

`churn.py` writes for the first 2 minutes: transactions of 270 jobs seen again and 30 changed, which are then embedded again on the same 2 CPUs, as the worker does.

| Where | Jobs | p50 ms | p95 ms | p99 ms | Failed | Not sent | Result |
|---|---:|---:|---:|---:|---:|---:|---|
| Laptop (rehearsal) | 3,000 | 85 | **11,802** | 16,230 | 0 of 5,004 | 996 | **Miss** |
| Laptop (rehearsal) | 46,000 | 20,442 | **32,592** | 39,272 | 2 of 1,686 | 4,315 | **Miss** |
| B2ls_v2 | both | not run | | | | | |

The same runs, split by time:

| Jobs | Window | p50 ms | p95 ms | p99 ms |
|---:|---|---:|---:|---:|
| 3,000 | **While writing (first 2 minutes)** | 7,994 | **15,429** | 19,613 |
| 3,000 | The next 30 seconds | 796 | 7,575 | 10,250 |
| 3,000 | The rest | 64 | 118 | 386 |
| 46,000 | **While writing (first 2 minutes)** | 27,799 | **38,241** | 44,604 |
| 46,000 | The next 30 seconds | 25,143 | 34,106 | 36,990 |
| 46,000 | The rest | 2,755 | 24,908 | 29,665 |

The two failures were server errors after waiting 30 seconds for a database connection.

### Why

Every write to `jobs` makes the in-memory index of the API out of date. Until it is rebuilt, each search runs the slow SQL path. Three things add up:

1. The API tries to rebuild while the writes go on. By the time an index is ready, it is out of date again. At 3,000 jobs it built three such useless ones.
2. A rebuild shares the CPUs with the searches and the embedding:

   | Jobs | Rebuild with no load | Rebuild during the run | Usable index after the last write |
   |---:|---:|---:|---:|
   | 3,000 | 0.7 to 1.0 s | 27 to 29 s, the last one 6 s | 24 s |
   | 46,000 | 10.2 to 10.4 s | 61 to 73 s | 2 min 10 s |

3. Requests that waited still have to be served afterwards.

### What a user notices

- **During ingest at this traffic**, a search takes about 8 seconds and sometimes 15 or more, instead of under 0.2. With 3,000 jobs no request fails.
- **How long per day:** 16 ingest runs are scheduled (8 sources, twice a day), or 17 with HN on. If each wrote for 2 minutes, like here, searches would be slow for about 40 minutes a day with 3,000 jobs, and about 70 with 46,000. The real length of the runs was not measured. On production, read it from `ingest_runs` (`finished_at - started_at`).
- Runs start between 03:30 and 05:20 and between 15:30 and 17:00 IST. **The afternoon runs fall in normal hours.**
- After a run, the queue fills in missing job details one job at a time. Each one that changes a job also makes the index out of date. This is not in the numbers.
- Real traffic is far below 20 requests a second, so real waits should be shorter. That case was not measured.

### Options at that time

The first one is now done.

| Option | Effect | Cost |
|---|---|---|
| Keep using the old index until the new one is ready | Removes most of the slow path. SQL already checks every result again, so closed jobs cannot appear | New jobs show up only after the rebuild |
| Mark the index out of date only when something that search uses has changed | Most writes only update "last seen" | Needs a careful trigger and tests |
| Wait until the writes stop before rebuilding | No more useless rebuilds | On its own, searches stay on the slow path |
| Move the afternoon runs to the night | Fewer people affected | Jobs are up to a day old |
| More CPUs, or the worker on another machine | Helps A and C too | Money, and the budget is tight |

For A at 46,000 and for C, first profile one search to see where the CPU time goes. Production has about 3,000 jobs, so C is the miss that matters today, along with B.

## Method

- **Code of the first runs:** `0b1f5a5`. No application code changed after it in this plan. One API process, FastEmbed with 2 threads, `config/ranking.yaml` as shipped (MMR and the feedback vector on).
- **Machine:** Intel Core i5-13500H laptop. The API, database and writer share CPUs 0 and 1, which are one physical core. k6 runs on CPUs 4 to 7. Limits: API 1 GiB, database 1.5 GiB. On the target k6 shares the 2 CPUs, which makes that result a little pessimistic.
- **Data:** synthetic jobs with real embeddings. 3,000 separate jobs, or 2,000 copied 23 times with noise. 260 queries, each with a random word, so that no query embedding comes from the cache.
- **Each run:** new API container, 1 minute at 1 request a second, then 5 minutes at 20.
- **Order:** A, C, B at 3,000 jobs, then at 46,000. B is last because it leaves dead rows behind.
- **No LLM.** Its stand-in fails at once, so the searches that would ask it (under 0.5%) return degraded results. A real call would take longer.
- **The rate limiter is off only in the bench container**, which listens on 127.0.0.1. Production limits do not change: one address gets 300 searches an hour, so nobody can send this load from one place.

Commands, for a laptop and for the target VM: [bench/README.md](../../bench/README.md).

## Every first run

Load and memory are for the 5 measured minutes. "Other work" is what the rest of the machine used, in CPUs. A run over 1.6 would be invalid. That limit was set before the first run and not changed.

| Run (UTC, 2026-12-23) | p50 / p95 / p99 ms | k6 exit | API CPU, memory | Database CPU, memory | k6 CPU | Other work |
|---|---|---|---|---|---|---|
| A-3k-5, 20:06 | 69 / 152 / 288 | 0, pass | 185%, 410 MiB | 16%, 183 MiB | 3% | 0.97, valid |
| C-3k-6, 20:24 | 2,807 / 6,892 / 9,124 | 99, miss | 180%, 449 MiB | 21%, 229 MiB | 3% | 0.59, valid |
| B-3k-1, 20:31 | 85 / 11,802 / 16,230 | 99, miss | 140%, 442 MiB | 26%, 260 MiB | 2% | 0.21, valid |
| A-46k-1, 20:37 | 112 / 398 / 660 | 99, miss | 184%, 486 MiB | 17%, 226 MiB | 2% | 0.21, valid |
| C-46k-1, 20:44 | 6,224 / 11,830 / 15,099 | 99, miss | 183%, 511 MiB | 19%, 259 MiB | 2% | 0.18, valid |
| B-46k-1, 20:51 | 20,442 / 32,592 / 39,272 | 99, miss | 92%, 670 MiB | 91%, 303 MiB | 1% | 0.18, valid |

The writer used 84% and 40% of a CPU in the two B runs. It wrote 14 and 7 batches instead of the 24 planned, because each one took longer than its 5 seconds. No container restarted or ran out of memory. No measured run was repeated.

**Not started.** These attempts ended before the measured part, so they have no result:

| Attempts | Why |
|---|---|
| A-3k-1, 2, 3 | Another project's tests were using the CPUs |
| A-3k-4 | Stopped by hand for the same reason |
| C-3k-1 to 5 | The whole laptop stalled (load up to 237) |

**Trials of the script**, not results: B at 3,000 jobs for 45 seconds with 10 seconds of writes (p95 8.6 s), and C for 20 seconds with k6 on the API's CPUs.

Raw output: `.planning/phases/06-better-results-launch-readiness/bench/`.

## Limits

- A laptop core is much faster than a burstable Azure vCPU. **Expect the target to be slower**, also without CPU credits running out.
- Synthetic jobs share a small vocabulary, and the 46,000 are near-copies of 2,000.
- The writer does not run the dedupe, expiry and ghost-job steps of a real ingest run.
- One user made every search in C. Many users would also need more database work.
- One run per scenario, so small differences between rows mean nothing.
