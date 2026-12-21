# Phase 4 relevance scoring

The owner approved leaving reranking disabled by default after the 2026-12-21 synthetic trial. Use the deterministic feature ordering and reasons. The measured top-20 provider p95 of 4,390 ms alone exceeded the 3,000 ms HTTP target. The [Phase 3 loaded HTTP p95](../../.planning/phases/03-hybrid-search-eval-baseline/bench/local-retrieval/NOTES.md) of 55.74 ms leaves at most 2,944.26 ms. This is an optimistic allowance before profile overhead. Keep the opt-in timeout within that budget and never split the 20 candidates into parallel requests.

## OpenRouter trial

The approved ceiling was 16 calls and $0.50. One cold 20-job schema warmup took 2,800 ms with 1,308 input and 309 output tokens. Five interleaved samples per size followed using anthropic/claude-haiku-5.5, compact synthetic job descriptions, structured scores only, reasoning off and no retries. No real résumé or posting data was sent. All 16 gateway records succeeded. The gateway ledger totaled $0.003150 including warmup. Costs use project prices rounded per request.

| Jobs | Warm samples (ms) | Median ms | Nearest-rank p95 ms | Jobs/s | Input tokens | Output tokens | Cost USD |
|---|---|---:|---:|---:|---:|---:|---:|
| 5 | 3219, 1431, 2322, 1545, 1396 | 1545 | 3219 | 2.52 | 3675 | 420 | 0.000580 |
| 10 | 1693, 6218, 2204, 2457, 2511 | 2457 | 6218 | 3.32 | 4635 | 795 | 0.000860 |
| 20 | 4390, 3048, 2058, 2290, 2379 | 2379 | 4390 | 7.06 | 6540 | 1545 | 0.001425 |

These are gateway latency measurements recovered from llm_calls for bench_70b89098e3f6 after a session interruption. The temporary CLI report did not survive. Post-response ID validation outcomes and full wall times are unavailable. Five samples give a maximum as the p95 estimate. Fake-provider tests cover malformed batches and provide no timing evidence.

From backend, run `uv run python -m ranker.spike.rerank_bench` for a dry estimate. A new paid run requires fresh authorization, a migrated scratch database, a provider key and explicit limits such as `--live --samples 5 --max-calls 16 --max-usd 0.50`. The CLI reports end-to-end call times including validation.
