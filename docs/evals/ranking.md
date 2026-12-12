# Ranking eval (guest search)

**Purpose.** Measure how well guest search orders real jobs for realistic seekers, compare retrieval variants and ranking weights, and gate regressions in CI (EVAL-08).

**Measured:** 2026-12-11. Plan 03-14, on the dataset built in plan 03-13.

## Run it

```bash
cd backend
# 1. Load the frozen snapshot into a scratch Postgres (pgvector PG18). The file is in the
#    private eval-data repo, release snapshot-v1.
uv run ranker eval snapshot load --gz ../evals/data/job_pool_snapshot.jsonl.gz --replace
# 2. Score the production config. Add --variant lex|vec|hybrid|hybrid_signals or
#    --ranking-config PATH to compare.
uv run ranker eval ranking --out ../evals/results
# 3. The CI gate (fails if nDCG@10 drops more than 0.02 below evals/baseline.json).
uv run ranker eval ranking --mode no-llm --baseline ../evals/baseline.json --max-drop 0.02
```

## Dataset

| Item | Value |
|---|---|
| Snapshot | 1692 active jobs as of 2026-11-22T19:32Z, `BAAI/bge-small-en-v1.5`, sha256 `b8426bcf…` |
| Personas | 13 (`evals/data/personas.jsonl`): fresher to lead, 7 Indian metros plus remote-India, 8 role families, 5 with explicit filters |
| Pool | 243 persona–job pairs: union of the top 20 from lex, vec, hybrid and hybrid_signals |
| Grades | 0 irrelevant: 63 · 1 weak: 131 · 2 relevant: 42 · 3 ideal: 7 |
| Graded by | `anthropic/claude-haiku-5.5` via OpenRouter, rubric v1, $0.048 for 243 calls |
| Human review | **0 of 243.** An owner pass was discarded (all 29 grades were 3, including clear mismatches). The seeded 20% sample (49 pairs) was instead re-graded blind by a second model; see below |

**Coverage caveats:**
- **Thin pools.** Pune, Chennai and Mumbai personas have tiny pools (p03 1, p05 3, p12 2, p13 0). p13 has no judgments and is skipped, so the metrics cover 12 personas.
- **Small sample.** With 12 personas the 95% bootstrap intervals are wide. Treat differences under about 0.1 nDCG as noise.
- **Few ideal matches.** Only 7 pairs are grade 3, so MRR (first grade-3 hit) is near zero for every variant. nDCG@10 is the headline metric.

## Agreement (second-model check, not human)

The seeded 20% sample (`select_review_indices(243, 0.2, seed=7)`, 49 pairs) was re-graded by
`anthropic/claude-opus-5-5` with rubric v1. It saw the same persona and posting text as the
review CLI and did not see Haiku's grades. Grades are in `evals/data/second_grader.jsonl`.

| n | Exact | Within 1 | Weighted kappa (quadratic) | Weighted kappa (linear) |
|---|---|---|---|---|
| 49 | 75.5% | 100% | 0.78 | 0.68 |

- **Direction.** Haiku is slightly more generous: its mean grade is 0.16 higher. Most disagreements are Haiku 1 / Opus 0 (5 pairs) and Haiku 2 / Opus 1 (4 pairs). These are postings in the right broad area but with a hard mismatch, such as remote limited to Germany or Switzerland, EMEA-only, or a manager role for an IC request.
- **What this shows.** Two models from the same vendor agree under the same rubric. It is **not** a human check (EVAL-02, D-14): shared blind spots would not show up here, and no human grade overrides any Haiku grade. The judgments file is unchanged.
- **Discarded owner pass.** A first owner pass recorded 3 for all 29 pairs it covered. That included an SAP functional role for a fresher Python request and a manufacturing test role for a data-engineer request. This looked like a stuck key, not real judgments, so with the owner's agreement the pass was reset and not used.
- **Still open.** A real owner blind review (`ranker eval review --blind --fraction 0.2 --seed 7`, then `ranker eval agreement`).

## Retrieval variants (current production weights v2)

| Variant | nDCG@10 | 95% CI | Recall@50 | MRR | P@5 |
|---|---|---|---|---|---|
| lexical only | 0.612 | 0.418–0.790 | 0.964 | 0.023 | 0.183 |
| vector only | 0.601 | 0.402–0.786 | 0.914 | 0.059 | 0.167 |
| hybrid RRF | **0.638** | 0.443–0.812 | 0.967 | 0.040 | 0.200 |
| hybrid + signals (weights v2) | 0.562 | 0.382–0.731 | 0.956 | 0.041 | 0.167 |

**What the variants show:**
- **Hybrid beats either leg alone,** which supports fusing the lexical and vector legs.
- **The guest signals lowered nDCG** (freshness, region certainty, salary known, ghost penalty).
- **The judge can't see those signals.** It grades relevance from the posting text and doesn't value freshness or ghost risk, so it can't reward them.
- **The signals stay.** Freshness and ghost filtering matter to real users, so they are kept, but lighter (see below).

## Weight candidates (variant hybrid + signals)

| Config (`evals/configs/`) | Change from v2 | nDCG@10 | 95% CI | Recall@50 | MRR | P@5 |
|---|---|---|---|---|---|---|
| a_current | none (v2) | 0.562 | 0.382–0.731 | 0.956 | 0.041 | 0.167 |
| b_recency_heavy | recency 0.30, τ 7 days | 0.535 | 0.361–0.700 | 0.956 | 0.031 | 0.167 |
| c_region_ghost_heavy | region 0.25, ghost 0.50 | 0.555 | 0.378–0.721 | 0.900 | 0.037 | 0.167 |
| **d_signals_light** | recency 0.05, region 0.03, salary 0.02, ghost 0.10, seniority 0.02 | **0.603** | 0.422–0.765 | 0.956 | 0.052 | 0.183 |

**Winner by nDCG@10:** d_signals_light. It is now `backend/config/ranking.yaml` version 3, pipeline `6b872593cae6`. ADR 0005 records the decision.

## Baseline and CI gate

`evals/baseline.json` holds the gate's reference numbers:

| Field | Value |
|---|---|
| nDCG@10 | 0.603 |
| Recall@50 | 0.956 |
| MRR | 0.052 |
| P@5 | 0.183 |
| Pipeline | `6b872593cae6` |
| Snapshot sha256 | `b8426bcf…` |

- **Determinism.** Two local gate runs produced identical result JSON, ignoring timestamps. Both passed with a drop of 4e-6.
- **The CI job `eval-gate`** downloads the snapshot with the `EVAL_DATA_TOKEN` secret. Until the owner adds that secret, the job skips with a notice.

## Limits

- **No human agreement yet:** one LLM judge, cross-checked only by a second model (quadratic kappa 0.78 on 49 pairs).
- **Small sample:** 12 personas.
- **Stale snapshot:** the 2026-11-22 snapshot predates the board expansion of 2026-11-28.
- **Next step:** re-snapshot and re-pool after the source-expansion plans (02-19, 02-20, 02-21) to cover more cities.
