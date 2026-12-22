# Independent pooled ablation

Snapshot `b8426bcfdbd79d0cb2b252a61406b37461eb62124b0ada55bd84933e0d6c3ba9`
Loaded ranking inputs `59f3bf13040386026bac9ed84f8c848d0a1ec9591070601d6f2b797df4c7610b`
243 blind Codex grades across 12 personas. Skipped p13 without pooled jobs.

| Stage | nDCG@10 | 95% bootstrap interval | Recall@50 |
|---|---:|---:|---:|
| lexical | 0.4081 | 0.2563 to 0.5496 | 1.0000 |
| vector | 0.4183 | 0.2723 to 0.5508 | 0.9372 |
| hybrid | 0.4494 | 0.2855 to 0.6044 | 1.0000 |
| features | 0.4814 | 0.3113 to 0.6376 | 1.0000 |
| tuned | 0.4695 | 0.3090 to 0.6165 | 1.0000 |
| + rerank | 0.5295 | 0.3344 to 0.7126 | 1.0000 |
| + personalisation | 0.5418 | 0.3473 to 0.7223 | 1.0000 |

Persona count for recall is 6.
Haiku used 19 calls. Median 2372 ms, p95 3263 ms, total USD 0.004339.
6 batches exceeded the optional 2.8 s production deadline.
Exact grade agreement with Codex was 0.432.
Jev comparison skipped. Classifier entitlement, pinned model and pricing remain unverified.

| Test persona | Test pairs | Training personas | Selected trial |
|---|---:|---:|---:|
| p01 | 35 | 11 | 13 |
| p02 | 12 | 11 | 22 |
| p03 | 1 | 11 | 22 |
| p04 | 6 | 11 | 22 |
| p05 | 3 | 11 | 22 |
| p06 | 41 | 11 | 13 |
| p07 | 17 | 11 | 13 |
| p08 | 8 | 11 | 22 |
| p09 | 43 | 11 | 13 |
| p10 | 39 | 11 | 22 |
| p11 | 36 | 11 | 22 |
| p12 | 2 | 11 | 22 |

## Interpretation and replay

The tuned weights scored below the original feature weights. Keep the defaults. The highest point estimate includes simulated feedback and cached Haiku scores. The intervals overlap widely and six personas have no grade of 2 or higher. Treat the difference as exploratory.

- Phase 3 supplied the frozen pool. Codex reviewed 49 pairs and then 194 additional pairs blind to Haiku. There were zero human grades. The pool and labels differ from the full Phase 3 baseline comparison.
- Rankings are restricted to judged jobs. Only six personas have any grade of 2 or higher and contribute to recall. Each pool has at most 43 jobs, so recall at 50 mostly measures pool coverage. All twelve contribute to nDCG.
- The seeded search compares 25 fixed weight vectors. Each outer fold selects weights using the other eleven personas, validating each in turn. The [final weights](../../evals/configs/personalised.yaml) use all twelve only for a separate refit. See the [tuning metrics](tuning.json) and [comparison data](ablation.json).
- The feature stages use production rank with reconstructed roles and query skills. The last row adds one synthetic saved-job exemplar per persona from the fixed fixtures. Haiku scored the pooled jobs in batches of up to twenty using restricted fields. Only the first twenty feature-ranked jobs can receive a score blend. Replay uses all validated responses including late ones, so this estimates offline quality.
- The timings above cover successful scoring calls. One additional attempt failed after 5,073 ms with zero recorded cost, for 20 total attempts against a cap of 24. The gateway recorded USD 0.004339 against a USD 0.50 cap. Even reserving USD 0.02 for the failed request stays within budget. The latency misses support leaving live reranking disabled.

From `backend`, point `DATABASE_URL` at the checksum-verified Phase 3 evaluation database migrated through 0012. Use the frozen BGE model with `EMBEDDER=fastembed`. Run `uv run ranker eval ablation --out /tmp/ablation` for an offline comparison or `uv run ranker eval tune --out /tmp/tune` for the separate weights. The command emits the table and fold details above. This interpretation records the original collection run.

The snapshot loader checks the compressed archive against its manifest before loading. Replay checks the archive again when present and verifies the ordered ranking inputs from all 1,692 active canonical jobs before and after retrieval. The pinned digest in `evals/data/ablation_inputs.sha256` was computed from the verified evaluation database. Regenerate it only after an intentional snapshot update and a fresh verified load.
