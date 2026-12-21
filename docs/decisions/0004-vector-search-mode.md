# ADR 0004: Vector search mode and the search latency SLO at ~46k jobs

Status: accepted (Phase 3, plan 03-12), revisited in the gap closure below. Date: 2026-11-23. The SLO miss recorded here is an open gap, not a closed item.

## Context

SRCH-03 asks for a recorded exact-versus-HNSW decision and SRCH-06 asks for search p95 < 300 ms at 20 rps without rerank. The background (STACK.md verdict #1):

- pgvector's default `hnsw.ef_search` is 40, so an HNSW scan returns at most 40 rows whatever the `LIMIT`. `apply_vector_mode("hnsw")` therefore sets `hnsw.ef_search = 200` and iterative scan (`relaxed_order`).
- A CTE referenced twice is materialised by Postgres, so the vector leg must not read from a shared `base` CTE if it is to use the index.
- Evaluation always runs `exact` (D-16), so the choice only affects production latency, not the eval numbers.

Today's index is small (1,838 active jobs), so the question is what happens at the 10k-50k rows the project is sized for. We measured it on the production VM.

## Method

- **Host:** the production VM, Azure B2ls_v2 (2 vCPU burstable, 4 GB). The benchmark ran next to the live stack (prod api, worker, web, caddy and db were up) on 2026-11-22 between about 18:50 and 19:30 UTC.
- **Data:** database `ranker_bench`, 1,838 real jobs cloned x25 = 45,950 rows with jittered embeddings (jitter 0.02, seed 7), 919 MB, loaded in 108 s (`ranker.spike.bench_clone`). The first load failed with `DiskFull: could not resize shared memory segment ... No space left on device` during the parallel HNSW build, because Docker's default `/dev/shm` for the db container is 64 MB. The rerun used `PGOPTIONS='-c max_parallel_maintenance_workers=0 -c maintenance_work_mem=256MB'`.
- **S1, EXPLAIN matrix** (`ranker.spike.bench_explain`): 30 runs x 5 queries per cell. Modes: `exact`, `hnsw` (ef_search 200 + iterative scan), `hnsw+index` (the same with `enable_seqscan` off, to see what the planner does when forced). Filter sets: none, city, city + salary + seniority. Each leg (lex, vec, hybrid, set_aside) and the full search is timed.
- **S3, k6:** 20 rps for 5 minutes, cold cache, 1 uvicorn worker, rate limit off, LLM fallback off, against a bench api container pointed at `ranker_bench`.
- **CPU credits:** the B2ls_v2 credit balance before and after was **not captured** (the owner did not provide readings). The VM is burstable, so part of the slowness may be credit throttling; we cannot separate that from real query cost. The k6 run saturated both cores (db container 193% CPU), so a credit-limited baseline would only make it worse.
- Raw outputs are in `.planning/phases/03-hybrid-search-eval-baseline/bench/` (`explain.json`, `clone.json`, `k6_exact_cold.txt`, `stats_pre.txt`, `stats_post.txt`).

## Results

### S1: full search latency at 45,950 rows (ms, p50 / p95)

| mode | no filter | city | city + salary + seniority |
|---|---|---|---|
| exact | 1395 / 2799 | 1064 / 2058 | 987 / 1753 |
| hnsw | 1422 / 2751 | 1127 / 2101 | 1025 / 1912 |
| hnsw+index (seqscan off) | 1417 / 2748 | 1050 / 2059 | 988 / 1855 |

No mode is meaningfully faster than another. The difference between modes is inside the run-to-run noise.

### S1: where the time goes (exact mode, ms, p50 / p95)

| filters | lex | vec | hybrid (lex+vec+fuse) | set_aside | full search |
|---|---|---|---|---|---|
| none | 416 / 996 | 214 / 360 | 863 / 1980 | 800 / 2054 | 1395 / 2799 |
| city | 132 / 262 | 62 / 121 | 216 / 346 | 797 / 1582 | 1064 / 2058 |
| city + salary + seniority | 62 / 121 | 42 / 43 | 121 / 195 | 896 / 1535 | 987 / 1753 |

For any filtered search, the set-aside/relax count query takes roughly 800-900 ms at p50, which is 75-90% of the full search. Retrieval plus fusion alone is 121-216 ms p50 (195-346 ms p95) with filters. Without filters retrieval is 863 ms p50. The guest default geo filter is always active, so the set-aside query ran on every search.

### S1: query plans

- The vector leg is a **Seq Scan on jobs in every mode**. HNSW (`jobs_embedding_hnsw`) is never chosen, even in `hnsw` mode. With `enable_seqscan` off the planner switches to a bitmap scan on `jobs_source_scope_active`, still not HNSW. This confirms that `ORDER BY dist, j.id` (the `j.id` tie-breaker) stops Postgres from using the index for ordering: HNSW can only satisfy `ORDER BY embedding <=> q` with nothing after it.
- The lexical leg is a **Seq Scan on jobs** in every mode, including `hnsw+index` where seqscan is disabled. The GIN indexes (`jobs_tsv_gin`, `jobs_skills_tsv_gin`) are used only inside the hybrid and set-aside statements when seqscan is forced off, and then it does not help (hybrid is still 559 ms p50 unfiltered).
- The set-aside query seq-scans `jobs` twice per run plus a bitmap heap scan; its cost is independent of filter selectivity.

### S3: k6, 20 rps for 5 minutes, exact mode, 1 worker, cold cache

| metric | value |
|---|---|
| http_req_duration p95 | 51.68 s |
| http_req_duration p99 | 56.12 s |
| median | 30.04 s |
| http_req_failed | 71.02% (635 of 894) |
| requests completed | 894 (2.7 req/s achieved) |
| dropped iterations | 5,094 |
| db container CPU | 193% (both cores saturated) |
| db memory | 472 MiB to 550 MiB |
| bench api memory | 323 MiB |
| host memory | fine, no swap |
| CPU credit balance before/after | not captured |

Every k6 threshold failed. The server ran about 2.7 requests per second against an offered 20, so the queue grew until requests timed out. One search costs on the order of 1 second of CPU at this size, so two cores cap throughput at roughly 2 rps, which matches the observation.

## Decision

1. **`vector_mode` stays `exact`.** HNSW gives no benefit while the tie-breaker blocks index ordering, and there is no latency to win back from it in any measured cell. The config is unchanged.
2. **The SLO is not met at ~46k rows on this VM.** Measured p95 for one unloaded search is 1.7-2.8 s and the k6 run collapsed at 20 rps (p95 51.7 s, 71% failed). SRCH-06 at production-size data is **not achieved**; it remains an open gap.
3. **At today's 1,838 rows production is fine.** The prod search for "backend python bengaluru 10 LPA remote ok" returned 20 items, not degraded. As a rough extrapolation (not a measurement) of the roughly linear sequential-scan cost, a filtered search at 1.8k rows would take tens of milliseconds, and at about 5k rows would land near 200-250 ms p95. Latency should be measured in production (Prometheus histogram) rather than trusted from this extrapolation.
4. **Set-aside is now conditional (done in this plan).** `set_aside_when_results_below: 20` in `ranking.yaml`. The set-aside/relax query runs only when fewer than 20 candidates were fused, because the counts exist to explain a short list. A full pool (20 or more) returns `set_aside: []` and `relax: []`. Setting the key to 0 restores the old always-on behaviour. This removes about 800 ms of the p50 for typical full-page searches. It has **not been re-benchmarked on the VM**: by arithmetic from the table above, the filtered p50 would fall to roughly 120-220 ms and p95 to roughly 200-350 ms at 46k rows, which is still borderline against 300 ms and still far from 20 rps on two burstable cores (about 5-8 req/s at best). Treat these as expectations to verify.
5. **Product consequence of 4.** When a page is full, the UI no longer shows "N jobs set aside by city" and relax suggestions. The geo set-aside note in particular disappears for broad queries. Short or empty result lists, which is where those hints matter, are unaffected. On 2026-12-20 the owner accepted this UI-06 trade-off. Always-on HTTP p95 reached 45,553.57 ms for 200 jobs and 45,457.68 ms for 100 jobs against the 300 ms target.
6. **`shm_size: 256mb` on the prod db service** (`deploy/compose.prod.yaml`) so parallel index builds and parallel query workers do not hit the 64 MB `/dev/shm` default. It takes effect on the next db container recreate; this plan did not touch the server.

## Follow-ups for a gap-closure plan (ranked by expected gain)

1. **Done here:** conditional set-aside (about 800 ms p50 saved on full pages). Verify with a re-bench.
2. **Drop `j.id` from the inner vector `ORDER BY`** so HNSW can order, with the tie-break in the outer query (rank ties on distance are rare with float embeddings but must stay deterministic for eval, so order by `dist, id` outside the limit). Then re-run S1: HNSW should win the vec leg clearly (214 ms exact unfiltered). Filtered HNSW needs the iterative scan, and the choice between modes should be made on nDCG/Recall@50 as well as latency.
3. **Make the lexical leg use the GIN index:** a `tsv @@ query` filter before ranking, with a `LIMIT`, so the planner uses `jobs_tsv_gin` instead of ranking all rows (lex is 416 ms p50 unfiltered, the largest leg after set-aside).
4. **Apply `shm_size`** by recreating the db container at the next deploy window (config change made here).
5. **Trigger to act:** start the SQL rewrites (2 and 3) before the active index passes **5,000 jobs**, or sooner if the production search p95 exceeds 300 ms for an hour, whichever comes first. The 20 rps target needs the rewrites even at that size; on 2 burstable vCPUs the exact-scan design is the bottleneck, not the VM.
6. Re-run S3 with CPU credit readings before and after, and with prod services idle, so credit throttling can be separated from query cost.

## Consequences

- SRCH-06 (p95 < 300 ms at production index size) and the 20 rps target are open phase gaps for verify-work. SRCH-03 is satisfied in that the benchmark is recorded on production-size data with the decision stated.
- Search stays on exact scan. Eval numbers are unaffected by this change because the set-aside result is not read by the eval harness.
- Because `ranking.yaml` changed, `pipeline_version` changes for new `search_logs` rows.

## Gap closure re-measure (2026-12, plans 03-16..03-19)

**SRCH-06: not met. Unloaded end-to-end p95 499.16 ms; 20 rps x 5 min p95 22650.32 ms, 0.061% failed; gap remains.**

SRCH-06 counts as "met on the local bench" only if BOTH hold: (1) the k6 run at 20 rps for 5 minutes (cold cache, 1 uvicorn worker, chosen vector_mode) has http_req_duration p95 < 300 ms and http_req_failed < 1%; and (2) the unloaded end-to-end API p95 is < 300 ms.

The unloaded run sends 1 request/s for five minutes through embedding, parsing,
retrieval, hydration, ranking and log insertion. SQL timings are diagnostic only.
At 20 offered requests/s the selected configuration sustained 5.26 requests/s.
Dropped iterations are absent from the HTTP failure rate.

### Method and decision

The [baseline](../../.planning/phases/03-hybrid-search-eval-baseline/bench/local-before/NOTES.md) and [post-change runs](../../.planning/phases/03-hybrid-search-eval-baseline/bench/local-after/NOTES.md) share 2,000 synthetic jobs embedded with fastembed and cloned 23 times with jitter 0.3. The API and PostgreSQL share two workstation cores. The burstable B2ls_v2 VM may be slower. After the next deploy the owner should repeat the [VM runbook](../../bench/README.md), record CPU credits before and after and append results here.

Use HNSW only if city full-search SQL p95 falls at least 20%, mean recall@100 is at least 0.95 and minimum recall at least 0.85 in every cell, and loaded HTTP p95 does not increase. Otherwise keep exact. City p95 changed from 786.92 to 618.06 ms (21.5% lower) and loaded HTTP p95 changed from 22650.32 to 20167.95 ms. Recall failed the rule. **Keep exact.** Evaluation stays exact.

Both runs used the original raw query vectors for diagnostic recall. HTTP uses parser-adjusted embedding text. The baseline already used HNSW on some local plans. The new vector ordering removes the inner id tie-breaker in HNSW mode and uses strict iterative ordering. The new lexical query binds PostgreSQL-produced tsqueries. SQL timings exclude the separate resolution round trip, which HTTP includes.

Two of five broad OR queries matched every row in the synthetic corpus. The unfiltered exact lexical p95 was 433.27 ms versus 175.58 ms for vectors. PostgreSQL still chose sequential lexical scans despite GIN availability. Candidate follow-ups include a bounded title and skills tsvector, ts_rank in place of ts_rank_cd, or a match-count cap. Each changes ranking and needs an evaluation on the private snapshot.

## Local search benchmark, before

13th Gen Intel(R) Core(TM) i5-13500H, DB and API on CPUs 0–1, k6 on 4–7. 46,000 active canonical jobs.
Load averages at S1 start were [1.58837890625, 2.455078125, 1.7607421875]. The environment logs include other running containers.
Each SQL cell reports p50 / p95 in ms across 30 measurements after warmup. Full includes unconditional set-aside.

API image 7385adb. SQL harness 3b1a967 includes the filter changes but uses the original retrieval statements.

| Mode | Filters | Lex | Vec | Hybrid | Set-aside | Full |
| --- | --- | --- | --- | --- | --- | --- |
| exact | none | 253.59 / 764.09 | 153.36 / 183.38 | 405.8 / 943.26 | 460.93 / 1017.61 | 875.96 / 2002.97 |
| exact | city | 75.8 / 227.07 | 49.99 / 54.61 | 134.28 / 270.09 | 468.56 / 1021.62 | 583.8 / 1375.53 |
| exact | city+salary+seniority | 44.61 / 109.37 | 34.16 / 42.18 | 82.03 / 148.98 | 450.53 / 1013.4 | 561.02 / 1197.68 |
| hnsw | none | 252.72 / 771.16 | 1.9 / 3.32 | 404.21 / 944.44 | 446.08 / 1025.64 | 868.37 / 1955.52 |
| hnsw | city | 71.44 / 204.1 | 3.57 / 5.85 | 134.28 / 269.55 | 442.4 / 1044.98 | 612.86 / 1295.59 |
| hnsw | city+salary+seniority | 41.54 / 109.75 | 4.82 / 12.89 | 84.22 / 158.47 | 444.36 / 1034.18 | 556.93 / 1203.54 |
| hnsw+index | none | 253.18 / 794.72 | 2.42 / 3.64 | 402.98 / 945.28 | 447.94 / 1025.0 | 883.59 / 1948.2 |
| hnsw+index | city | 71.3 / 208.27 | 3.58 / 5.98 | 134.03 / 282.32 | 456.9 / 1032.84 | 612.67 / 1291.7 |
| hnsw+index | city+salary+seniority | 41.47 / 109.14 | 4.87 / 12.74 | 79.72 / 152.97 | 447.51 / 1030.65 | 545.65 / 1207.83 |

### Scan nodes

| Mode | Filters | Lex | Vec |
| --- | --- | --- | --- |
| exact | none | Seq Scan on jobs | Seq Scan on jobs |
| exact | city | Seq Scan on jobs | Seq Scan on jobs |
| exact | city+salary+seniority | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | none | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw | city | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw | city+salary+seniority | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | none | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city+salary+seniority | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |

### Recall@100

| Filters | Mean | Min |
| --- | --- | --- |
| none | 0.71 | 0.02 |
| city | 0.792 | 0.06 |
| city+salary+seniority | 0.882 | 0.46 |

### HTTP, five minutes cold

| Run | p95 ms | p99 ms | Failed % | Req/s | Dropped |
| --- | --- | --- | --- | --- | --- |
| k6_exact_cold | 22847.17 | 28553.26 | 0.122 | 5.24 | 4357 |

### Calibration against ADR 0004 (VM)

Local / VM ratios, p50 / p95

| Mode | Filters | Lex | Vec | Hybrid | Set-aside | Full |
| --- | --- | --- | --- | --- | --- | --- |
| exact | none | 0.610× / 0.767× | 0.717× / 0.509× | 0.470× / 0.476× | 0.576× / 0.495× | 0.628× / 0.716× |
| exact | city | 0.574× / 0.867× | 0.806× / 0.451× | 0.622× / 0.781× | 0.588× / 0.646× | 0.549× / 0.668× |
| exact | city+salary+seniority | 0.720× / 0.904× | 0.813× / 0.981× | 0.678× / 0.764× | 0.503× / 0.660× | 0.568× / 0.683× |

Sequential scan parity with the VM

| Mode | Filter | Lex | Vec |
| --- | --- | --- | --- |
| exact | none | yes | yes |
| exact | city | yes | yes |
| exact | city+salary+seniority | yes | yes |
| hnsw | none | yes | no |
| hnsw | city | yes | no |
| hnsw | city+salary+seniority | yes | no |
| hnsw+index | none | yes | no |
| hnsw+index | city | yes | no |
| hnsw+index | city+salary+seniority | yes | no |

| Unfiltered query | Lex matches | Share |
| --- | --- | --- |
| backend python bengaluru 10 LPA remote ok | 25208 | 54.80% |
| senior data engineer spark airflow hyderabad | 46000 | 100.00% |
| frontend react typescript remote | 13800 | 30.00% |
| devops kubernetes terraform pune | 5934 | 12.90% |
| machine learning engineer pytorch mumbai 25 LPA | 46000 | 100.00% |

Local SQL also exceeded the 300 ms budget for at least one exact full-search cell.

## Local search benchmark, after

13th Gen Intel(R) Core(TM) i5-13500H, DB and API on CPUs 0–1, k6 on 4–7. 46,000 active canonical jobs.
Load averages at S1 start were [1.1552734375, 3.20751953125, 4.525390625]. The environment logs include other running containers.
Each SQL cell reports p50 / p95 in ms across 30 measurements after warmup. Full includes unconditional set-aside.

| Mode | Filters | Lex | Vec | Hybrid | Set-aside | Full |
| --- | --- | --- | --- | --- | --- | --- |
| exact | employment+posted | 85.88 / 219.51 | 56.89 / 63.86 | 155.23 / 255.89 | 363.7 / 628.56 | 468.04 / 887.19 |
| exact | none | 176.63 / 433.27 | 152.46 / 175.58 | 302.27 / 583.32 | 313.4 / 612.89 | 601.14 / 1131.93 |
| exact | city | 85.08 / 222.97 | 47.22 / 47.94 | 113.78 / 268.58 | 325.58 / 664.74 | 442.57 / 786.92 |
| exact | city+salary+seniority | 39.93 / 150.02 | 36.95 / 40.75 | 80.54 / 186.49 | 311.32 / 627.15 | 415.51 / 752.2 |
| hnsw | employment+posted | 83.09 / 197.3 | 2.99 / 5.25 | 94.97 / 208.96 | 247.71 / 470.53 | 338.86 / 660.78 |
| hnsw | none | 163.12 / 427.0 | 1.85 / 3.48 | 190.67 / 433.67 | 246.35 / 482.98 | 409.45 / 870.66 |
| hnsw | city | 51.87 / 136.6 | 4.06 / 9.47 | 77.34 / 233.39 | 246.11 / 452.26 | 318.92 / 618.06 |
| hnsw | city+salary+seniority | 31.36 / 70.07 | 4.91 / 20.08 | 82.01 / 207.41 | 247.48 / 514.97 | 336.12 / 578.8 |
| hnsw+index | employment+posted | 82.87 / 196.84 | 2.93 / 5.01 | 96.07 / 220.4 | 174.08 / 481.04 | 266.58 / 703.79 |
| hnsw+index | none | 165.88 / 428.59 | 1.79 / 3.22 | 168.17 / 424.52 | 172.34 / 482.78 | 341.58 / 911.72 |
| hnsw+index | city | 51.35 / 125.58 | 3.72 / 6.97 | 75.93 / 154.19 | 171.34 / 475.99 | 246.11 / 633.56 |
| hnsw+index | city+salary+seniority | 31.55 / 69.74 | 4.88 / 20.22 | 81.84 / 112.55 | 173.57 / 484.89 | 261.43 / 584.01 |

### Scan nodes

| Mode | Filters | Lex | Vec |
| --- | --- | --- | --- |
| exact | employment+posted | Seq Scan on jobs | Seq Scan on jobs |
| exact | none | Seq Scan on jobs | Seq Scan on jobs |
| exact | city | Seq Scan on jobs | Seq Scan on jobs |
| exact | city+salary+seniority | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | employment+posted | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw | none | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw | city | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw | city+salary+seniority | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | employment+posted | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | none | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city+salary+seniority | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |

### Recall@100

| Filters | Mean | Min |
| --- | --- | --- |
| employment+posted | 0.718 | 0.05 |
| none | 0.71 | 0.02 |
| city | 0.76 | 0.05 |
| city+salary+seniority | 0.786 | 0.04 |

### HTTP, five minutes cold

| Run | p95 ms | p99 ms | Failed % | Req/s | Dropped |
| --- | --- | --- | --- | --- | --- |
| k6_exact_1rps | 499.16 | 697.96 | 0 | 1.0 | 0 |
| k6_exact_cold | 22650.32 | 25393.24 | 0.061 | 5.26 | 4361 |
| k6_hnsw_1rps | 440.81 | 562.41 | 0 | 1.0 | 0 |
| k6_hnsw_cold | 20167.95 | 22001.19 | 0 | 5.76 | 4210 |

### Change in SQL time, after minus before (ms)

| Mode | Filters | Lex | Vec | Hybrid | Set-aside | Full |
| --- | --- | --- | --- | --- | --- | --- |
| exact | none | -76.96 / -330.82 | -0.9 / -7.8 | -103.53 / -359.94 | -147.53 / -404.72 | -274.82 / -871.04 |
| exact | city | 9.28 / -4.1 | -2.77 / -6.67 | -20.5 / -1.51 | -142.98 / -356.88 | -141.23 / -588.61 |
| exact | city+salary+seniority | -4.68 / 40.65 | 2.79 / -1.43 | -1.49 / 37.51 | -139.21 / -386.25 | -145.51 / -445.48 |
| hnsw | none | -89.6 / -344.16 | -0.05 / 0.16 | -213.54 / -510.77 | -199.73 / -542.66 | -458.92 / -1084.86 |
| hnsw | city | -19.57 / -67.5 | 0.49 / 3.62 | -56.94 / -36.16 | -196.29 / -592.72 | -293.94 / -677.53 |
| hnsw | city+salary+seniority | -10.18 / -39.68 | 0.09 / 7.19 | -2.21 / 48.94 | -196.88 / -519.21 | -220.81 / -624.74 |
| hnsw+index | none | -87.3 / -366.13 | -0.63 / -0.42 | -234.81 / -520.76 | -275.6 / -542.22 | -542.01 / -1036.48 |
| hnsw+index | city | -19.95 / -82.69 | 0.14 / 0.99 | -58.1 / -128.13 | -285.56 / -556.85 | -366.56 / -658.14 |
| hnsw+index | city+salary+seniority | -9.92 / -39.4 | 0.01 / 7.48 | 2.12 / -40.42 | -273.94 / -545.76 | -284.22 / -623.82 |

| Mode | Filters | Leg | Before | After |
| --- | --- | --- | --- | --- |
| exact | none | lex | Seq Scan on jobs | Seq Scan on jobs |
| exact | none | vec | Seq Scan on jobs | Seq Scan on jobs |
| exact | city | lex | Seq Scan on jobs | Seq Scan on jobs |
| exact | city | vec | Seq Scan on jobs | Seq Scan on jobs |
| exact | city+salary+seniority | lex | Seq Scan on jobs | Seq Scan on jobs |
| exact | city+salary+seniority | vec | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | none | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | none | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |
| hnsw | city | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | city | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |
| hnsw | city+salary+seniority | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | city+salary+seniority | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |
| hnsw+index | none | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw+index | none | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw+index | city | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city+salary+seniority | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw+index | city+salary+seniority | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |

### Fallback share and the latency SLO

The offline rules check found the following model triggers before cache lookup.

| File | Triggers | Queries | Share |
| --- | --- | --- | --- |
| parse_queries.jsonl | 11 | 53 | 20.75% |
| personas.jsonl | 4 | 13 | 30.77% |
| queries.txt | 1 | 260 | 0.38% |
| All | 16 | 326 | 4.91% |

A fully parsed query skips the model, verified with a blocking gateway test.
A cache hit needs one indexed lookup in `llm_enrichment_cache`. The model call
on a miss has a 3 s timeout. The offline share describes original queries.
Cold k6 appends a random token and uses a fake provider, so these runs do
not measure real provider latency. The parser removes recognized posting windows
before evaluating numeric salary hints. Rechecking all 326 inputs after review
produced the same triggers and fragments.

**Confirmed by owner on 2026-12-20 (plan 03-20 checkpoint)**

SRCH-06 measures p95 for searches that require no model call. Report fallback cache misses separately using `search_logs.parse.fallback` and `parse_ms`.

### UI-06 (gap closure)

On 2026-12-20 the owner accepted showing counts and relaxation suggestions only when fewer than 20 candidates are fused. At 20 requested searches/s, the conditional policy had an HTTP p95 of 22,650.32 ms and 0.061% failures. Always counting over 200 jobs raised p95 to 45,553.57 ms with 54.241% failures. Reducing the window to 100 jobs yielded 45,457.68 ms and 55.184% failures. [Neither always-on option qualified](../../.planning/phases/03-hybrid-search-eval-baseline/bench/local-setaside/NOTES.md). The override applies only to UI-06. SRCH-06 remains unmet.

## Exact retrieval with an in-process projection, 2026-12-20

Plan 03-21 retains PostgreSQL as the source of truth. Two synthetic queries matched all 46,000 rows. Even after fixing the GIN and HNSW query shapes, broad lexical scoring and exact vector scans dominated latency. The API now keeps a disposable projection per process as an exception to the SQL-only retrieval design. No external search service, new model or query-result cache is involved.

- Build from active canonical jobs under repeatable read. Use PostgreSQL's own English and simple lexemes, compact weighted postings, filter columns and all 384 vector dimensions. Apply eligibility before selecting each top K. Preserve ascending job ID ties. For conditional counts below 20 results, use a separate unfiltered shortlist.
- Keep ambiguous postings for SQL evaluation. Retain cosine candidates within 0.001 of the cutoff to cover floating-point rounding. PostgreSQL rechecks filters, recomputes scores and distances, and runs the existing RRF and hydration. Exact mode continues to disable index scans locally. A differential test caught HNSW returning fewer hits when that setting was omitted.
- Migration 0008 changes a singleton revision in the same transaction as every jobs write statement, including truncation. A search checks the revision in its repeatable-read snapshot before pruning. Each worker publishes only complete builds, checks every 15 seconds and runs at most one rebuild at once. A failed check rolls back to a savepoint. Stale, absent or unsupported projections use the original SQL. Continuous writes can keep the API on that slower path, and concurrent job writers contend on the revision row.
- The projection permits 60,000 rows, 128 MiB of serialized posting text, seven million posting delimiters and a vocabulary guard at 200,000 terms. These bound input size. During refresh two generations can coexist. A varied corpus can consume more RAM than this synthetic workload. Check memory and ingestion churn on the target host before rollout.
- Set `SEARCH_PROJECTION=false` and restart the API for SQL-only operation. Leave migration 0008 in place during the switch. The same setting controls ranking evaluation. A schema rollback to 0007 removes the trigger, function and revision table.

The [five-minute local runs](../../.planning/phases/03-hybrid-search-eval-baseline/bench/local-retrieval/NOTES.md) on 46,000 jobs measured HTTP p95 of 45.98 ms at 1 request/s and 55.74 ms at 20 requests/s. Both passed without drops or HTTP errors. The API was healthy in about 17.4 seconds and used 447.5 MiB after the loaded run. Original and candidate exact ranking scores matched on the frozen snapshot. This supersedes the earlier local SRCH-06 failure. The fake provider produced 25 degraded responses across both runs. Real model misses remain a separate measurement.

Repeat on the target VM with CPU credit readings before and after each run, record memory through a refresh, and check latency during ingestion. The local synthetic result establishes the Phase 3 target only.
