# ADR 0005: Guest ranking weights (v3, signals-light)

- Status: accepted (2026-12-11, plan 03-14)
- Evidence: `docs/evals/ranking.md`, `evals/configs/`, `evals/baseline.json`

## Context

Guest search ranks the fused results (lexical + vector, RRF k=60) using this score:

`rrf_norm + recency·exp(-age/τ) + region_certain + salary_known − ghost − unknown_seniority`

The v2 weights (recency 0.15, region 0.10, salary 0.05, ghost 0.25, seniority 0.05, τ 14 days) were set by hand in plan 03-04.

Plan 03-13 built a graded pool:
- 13 personas
- 243 pairs
- graded 0–3 by `anthropic/claude-haiku-5.5`

## Options measured (nDCG@10 on 12 personas, frozen snapshot of 2026-11-22)

| Option | nDCG@10 |
|---|---|
| v2 weights | 0.562 |
| recency-heavy (0.30, τ 7) | 0.535 |
| region/ghost-heavy (0.25 / 0.50) | 0.555 |
| **signals-light** (0.05 / 0.03 / 0.02 / 0.10 / 0.02) | **0.603** |
| No signals (plain hybrid RRF), for reference | 0.638 |

## Decision

Adopt **signals-light** as `ranking.yaml` version 3 (pipeline `6b872593cae6`), and store it as the CI baseline (`evals/baseline.json`, gate: max nDCG@10 drop 0.02).

## Why not plain hybrid (0.638)?

- **The judge is blind to the signals.** It grades topical fit from the posting text, so it cannot reward freshness or penalise likely ghost jobs.
- **The gap is noise.** With 12 personas the confidence intervals overlap almost completely (0.42–0.77 vs 0.44–0.81).
- **Users still need the signals.** Keeping small signal weights preserves the product behaviour users need, such as not showing a six-month-old repost first, at a cost the eval can't distinguish from noise.

## Consequences

- **Pipeline version.** Search results shift slightly toward pure relevance. `pipeline_version` changes, so `search_logs` rows before and after can be told apart.
- **Revisit when:**
  - the owner's blind review gives the judge's agreement (kappa), or
  - a fresher, wider snapshot (after plans 02-19, 02-20 and 02-21) adds Pune, Chennai and Mumbai coverage, or
  - Phase 4 adds a freshness-aware judge prompt or real user feedback (save/skip).
