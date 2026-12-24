# Ranking eval (guest search)

**Purpose.** Measure how well guest search orders real jobs for realistic seekers, compare retrieval variants and ranking weights, and gate regressions in CI (EVAL-08).

Updated 2026-12-24 (plan 08-04): 35 graded job seekers instead of 12, on the same frozen jobs.

## Current results

No person graded these pairs. All grades come from `anthropic/claude-haiku-5.5`; the 49 that Codex re-scored in Phase 3 use its score.

| Variant | nDCG@10 (95% interval) | Recall@50 | MRR | P@5 | nDCG@10, first 12 |
|---|---|---|---|---|---|
| lex | 0.5834 (0.4991–0.6665) | 0.9351 | 0.0123 | 0.1714 | 0.5925 |
| vec | 0.6384 (0.5503–0.7197) | 0.8545 | 0.0554 | 0.2571 | 0.5908 |
| hybrid | **0.6744** (0.5883–0.7547) | 0.9642 | 0.0317 | 0.2571 | 0.6181 |
| hybrid_signals (live, gated) | 0.6013 (0.5258–0.6726) | 0.9652 | 0.0622 | 0.2400 | 0.5692 |

**The live ranking scores lower than plain hybrid.** The paired difference is −0.0731 (95% interval −0.1296 to −0.0224), so it is not noise. With 12 job seekers it could have been. "Signals" means freshness, region, known salary, ghost penalty, the company cap and MMR. The grader sees only how well the text fits, so it cannot reward a fresh or open job, but this is still a real cost in relevance. No weights were changed in this phase.

Against lex (+0.0179, −0.0462 to +0.0759) and vec (−0.0371, −0.0951 to +0.0221) the live ranking is not measurably different.

### What was added

| Item | Value |
|---|---|
| Job seekers | 40 (`p01`–`p40`). The 27 new ones were written without looking at which jobs the snapshot holds |
| Graded | 35. Five have no candidate jobs: `p13` (Chennai, hybrid), `p14` (Pune internship), `p28` (Kochi or Trivandrum), `p32` (Ahmedabad or Indore), `p36` (Kolkata) |
| Pairs | 933: the first 243, unchanged, and 690 new ones |
| New grades | 221 irrelevant · 349 weak · 113 relevant · 7 ideal |
| Cost | USD 0.135 for the 690 new grades |
| Second check | 138 of the new pairs (seeded 20%), graded blind by `anthropic/claude-opus-5-6` |
| Agreement | exact 63.8%, within 1 point 100%, kappa 0.694 quadratic, 0.559 linear |

- **Haiku is generous.** Its mean grade on the sample is 0.89, the second grader's 0.59. Most differences are Haiku 1 against 0. Compare variants with each other; do not read the score as an absolute.
- **The second check is lighter than Haiku's view.** It read each job's title, company, place, work mode, level, pay, skills and the first 260 characters of the description. Haiku read more of the description. Both models are from the same company. The grades are for comparison only and change no score.
- **The snapshot holds few jobs outside the big cities.** Four of the five empty results are smaller cities or an internship.
- **The baseline moved.** `evals/baseline.json` is now 0.6013, measured with the live ranking on 35 job seekers. The old one is kept in `evals/baseline_v1.json` (0.5781, 12 job seekers). The live ranking scores 0.5692 on those 12, so the new baseline accepts the 0.0089 that MMR cost in Phase 6.

Everything below is the Phase 3 record. `ablation`, `tuning` and `diversity` still describe those 12 job seekers and read `pool_v1.jsonl` and `baseline_v1.json`.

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

## Phase 3 dataset

| Item | Value |
|---|---|
| Snapshot | 1692 active jobs as of 2026-11-22T19:32Z, `BAAI/bge-small-en-v1.5`, sha256 `b8426bcf…` |
| Personas | 13 (`evals/data/personas.jsonl`): fresher to lead, 7 Indian metros plus remote-India, 8 role families, 5 with explicit filters |
| Pool | 243 persona–job pairs: union of the top 20 from lex, vec, hybrid and hybrid_signals |
| Grades | 74 irrelevant · 126 weak · 38 relevant · 5 ideal |
| Graded by | `anthropic/claude-haiku-5.5` via OpenRouter, rubric v1, $0.048 for 243 calls |
| Human review | **0 of 243.** An owner pass was discarded (all 29 grades were 3, including clear mismatches). The seeded 20% sample (49 pairs) was instead re-graded blind by a second model; see below |

**Coverage caveats:**
- **Thin pools.** Pune, Chennai and Mumbai personas have tiny pools (p03 1, p05 3, p12 2, p13 0). p13 has no judgments and is skipped, so the metrics cover 12 personas.
- **Small sample.** With 12 personas the 95% bootstrap intervals are wide. Treat differences under about 0.1 nDCG as noise.
- **Few ideal matches.** Only 5 pairs are grade 3, so MRR (first grade-3 hit) is near zero for every variant. nDCG@10 is the headline metric.

## Agreement (second-model check, not human)

The seeded 20% sample (`select_review_indices(243, 0.2, seed=7)`, 49 pairs) was re-graded by
`anthropic/claude-opus-5-5` with rubric v1. It saw the same persona and posting text as the
review CLI and did not see Haiku's grades. Grades are in `evals/data/second_grader.jsonl`.

| n | Exact | Within 1 | Weighted kappa (quadratic) | Weighted kappa (linear) |
|---|---|---|---|---|
| 49 | 75.5% | 100% | 0.78 | 0.68 |

- **Direction.** Haiku is slightly more generous: its mean grade is 0.16 higher. Most disagreements are Haiku 1 / Opus 0 (5 pairs) and Haiku 2 / Opus 1 (4 pairs). These are postings in the right broad area but with a hard mismatch, such as remote limited to Germany or Switzerland, EMEA-only, or a manager role for an IC request.
- **What this shows.** Two models from the same vendor agree under the same rubric. It is **not** a human check (EVAL-02, D-14): shared blind spots would not show up here, and no human grade overrides any Haiku grade. Opus grades are for comparison only.
- **Discarded owner pass.** A first owner pass recorded 3 for all 29 pairs it covered. That included an SAP functional role for a fresher Python request and a manufacturing test role for a data-engineer request. This looked like a stuck key, not real judgments, so with the owner's agreement the pass was reset and not used.
- On 2026-12-21 the owner accepted the blind Codex review in place of the planned human subset for Phase 3.

## Independent Codex review

At the owner's request, Codex scored the same 49 seeded pairs across eight personas using grade-v1. The review used the seeker request, posting metadata and selected description excerpts, with prior grades hidden until scores were saved. The [AI ratings](../../evals/data/codex_grader.jsonl) contain 20 irrelevant, 23 weak, six relevant and zero ideal matches.

Against Haiku, 27/49 ratings matched exactly (55.1%) and 48/49 were within one point (98.0%). Quadratic weighted Cohen's kappa was 0.5524 and linear weighted kappa was 0.4059. This comparison uses the same sample as the Opus check. The original 243 grades are preserved. Each of the 49 reviewed pairs also carries an accepted `ai_review` with grader and score. A future human grade takes precedence. Run `uv run ranker eval agreement --ai` for the AI comparison. The default command reports zero human reviews.

## Accepted label results

Each entry shows the mean and 95% bootstrap interval. The pre-optimization code at `123ef85` used a temporary copy with accepted grades substituted for selected pairs. The optimized pipeline read the structured reviews. All four reports matched exactly, including per-persona metrics.

| Variant | nDCG@10 | Recall@50 | MRR | P@5 |
|---|---|---|---|---|
| lex | 0.5925 (0.4030–0.7730) | 0.9669 (0.9193–1.0000) | 0.0214 (0.0000–0.0456) | 0.1500 (0.0167–0.3167) |
| vec | 0.5908 (0.3942–0.7714) | 0.8955 (0.8003–0.9907) | 0.0573 (0.0000–0.1458) | 0.1833 (0.0667–0.3333) |
| hybrid | 0.6181 (0.4252–0.7949) | 0.9524 (0.8571–1.0000) | 0.0370 (0.0000–0.0787) | 0.2167 (0.0667–0.4000) |
| hybrid_signals | 0.5781 (0.4041–0.7320) | 0.9405 (0.8452–1.0000) | 0.0500 (0.0000–0.1139) | 0.1833 (0.0500–0.3500) |

Changing 22 scores moved nDCG@10 from 0.602996 to 0.578058 on both implementations, a label-only change of −0.024938. The reference uses the pre-optimization result on accepted labels. The tolerance remains 0.02.

## Historical retrieval variants with original labels and weights v2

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

## Historical weight candidates with original labels

| Config (`evals/configs/`) | Change from v2 | nDCG@10 | 95% CI | Recall@50 | MRR | P@5 |
|---|---|---|---|---|---|---|
| a_current | none (v2) | 0.562 | 0.382–0.731 | 0.956 | 0.041 | 0.167 |
| b_recency_heavy | recency 0.30, τ 7 days | 0.535 | 0.361–0.700 | 0.956 | 0.031 | 0.167 |
| c_region_ghost_heavy | region 0.25, ghost 0.50 | 0.555 | 0.378–0.721 | 0.900 | 0.037 | 0.167 |
| **d_signals_light** | recency 0.05, region 0.03, salary 0.02, ghost 0.10, seniority 0.02 | **0.603** | 0.422–0.765 | 0.956 | 0.052 | 0.183 |

**Winner by nDCG@10:** d_signals_light. It is now `backend/config/ranking.yaml` version 3, pipeline `6b872593cae6`. ADR 0005 records the decision.

## Phase 3 baseline

The reference, now in `evals/baseline_v1.json`, uses pipeline `9927e8968b8f` and the hybrid_signals row above. Two local evaluations reproduced 0.5780580004105417 with zero drop. CI checks the snapshot and judgments digests, runs exact search, and rejects a synthetic loss of 0.03. See the [CI evidence](ci-gate.md).

## Limits

- **No human agreement yet:** agreement between models cannot establish human preference.
- **Small sample:** 35 job seekers, 12 for the Phase 3 sections.
- **Stale snapshot:** the 2026-11-22 snapshot predates the board expansion of 2026-11-28.
- **Next step:** re-snapshot and re-pool after the source-expansion plans (02-19, 02-20, 02-21) to cover more cities.
