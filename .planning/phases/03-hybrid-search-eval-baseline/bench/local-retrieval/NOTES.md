# Exact search on 46,000 synthetic jobs

## Reproduction

The baseline code was `123ef85`. The measured image used `f076f9f`, including the projection size guards. The existing seed-7 synthetic database had 46,000 active canonical jobs. Apply migration 0008 to the benchmark database before starting. Leave the private snapshot in a separate database.

```bash
bench/local.sh image f076f9f ranker:retrieval
export BENCH_IMAGE=ranker:retrieval VECTOR_MODE=exact
out=.planning/phases/03-hybrid-search-eval-baseline/bench/local-retrieval
for r in 1 20; do
  bench/local.sh api
  bench/local.sh k6 "$out/k6_$r" "$r" 5m cold
  test "$(cat "$out/k6_$r.exit")" = 0 || exit 1
done
```

The API and database shared CPUs 0 and 1, with 1 GiB and 1.5 GiB limits respectively. One Uvicorn worker ran FastEmbed with two threads. Rate limits were disabled for the load generator on CPUs 4–7. The original 260-query mix and random suffixes exercise cold query embeddings after startup. The projection and model are loaded before readiness. PostgreSQL buffers can be warm. Backend tests ran on CPUs 2 and 3 during the light-load window. Environment files omit unrelated container names.

## Cost before pruning

One diagnostic EXPLAIN ANALYZE sample in milliseconds per statement, with exact ordering and sequential scans of both legs. Two broad queries matched the entire corpus. For repeated SQL measurements see [the previous benchmark](../local-after/NOTES.md).

| Filter | Lexical | Vector | Hybrid | Exclusion counts |
|---|---:|---:|---:|---:|
| None | 383.17 | 154.07 | 559.52 | 632.15 |
| City | 216.22 | 46.74 | 263.88 | 553.92 |

## Ranking parity

The checksum-verified 1,692-row frozen dataset used the original judgments and fixed evaluation time 2026-11-22T19:32:24.662612+00:00. From backend, run `uv run ranker eval ranking --mode no-llm --baseline ../evals/baseline.json --max-drop 0.02`. The original and both candidate runs produced identical per-persona and aggregate reports, excluding pipeline version. All three measured nDCG@10 of 0.6029956401440613 against 0.603, a 0.000004359856 drop. The same unjudged persona p13 was skipped throughout. Both candidate runs loaded the projection. Human grading remains pending under 03-22.

## HTTP results

| Offered rps | Requests | Achieved rps | Median ms | p95 ms | p99 ms | HTTP failures | Checks passed | Drops | Exit |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| [1](k6_1.json) | 300 | 1.000 | 31.23 | 45.98 | 69.41 | 0 | 600/600 | 0 | 0 |
| [20](k6_20.json) | 6,001 | 20.001 | 27.99 | 55.74 | 86.49 | 0 | 12,002/12,002 | 0 | 0 |

Both five-minute runs met the 300 ms target. The loaded run recorded one extra iteration relative to the nominal 6,000. All responses passed the HTTP 200 and items-array checks. Neither run recorded an empty result. HTTP percentiles include all requests.

The fake provider did not make real model calls. For the 299 and 5,977 searches requiring no fallback, server-side search p95 was 39.3 and 46 ms. One and 24 requests respectively entered failed fallback and returned degraded results. Their parse p95 was 8 and 6.85 ms and server-side search p95 was 35 and 32 ms. These figures do not estimate real provider cache miss latency. The separate three-second timeout remains in effect.

API recreation to healthy took 17.37 and 17.42 seconds. Docker reported 415.9 and 414.5 MiB API memory before load and 418.7 and 447.5 MiB afterwards. A sample during the loaded run showed 144.4% API CPU and 11.3% database CPU. These are point samples. Production VM credits, latency under repeated writes, and peak refresh memory remain unmeasured.
