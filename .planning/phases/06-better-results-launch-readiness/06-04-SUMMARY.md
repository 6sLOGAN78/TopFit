---
phase: 06-better-results-launch-readiness
plan: "04"
subsystem: ranking
tags: [mmr, diversity, feedback, evaluation]
requires:
  - phase: 06-03
    provides: "rocchio() and RankUser.feedback_vector"
provides:
  - "mmr() and diversify() in search/rank.py, used by the guest path and both exits of personalize"
  - "ranking.yaml: diversity.mmr_lambda 0.8, diversity.mmr_window 50, use_feedback_vector true"
  - "ranker eval diversity"
  - "ADR 0007, with the deviations from SPEC 10.4 for owner acceptance"
affects: [06-05, 06-10, 06-12]
tech-stack:
  added: []
  patterns:
    - "The pass rule is code (verdict), committed before the run it judges"
key-files:
  created:
    - backend/ranker/evals/diversity_eval.py
    - backend/tests/test_mmr.py
    - backend/tests/test_diversity_eval.py
    - docs/evals/diversity.md
    - docs/evals/diversity.json
    - docs/evals/feedback.md
    - docs/decisions/0007-diversity-and-feedback.md
  modified:
    - backend/ranker/search/rank.py
    - backend/ranker/search/config.py
    - backend/ranker/search/service.py
    - backend/ranker/search/sql.py
    - backend/ranker/services/recommendations.py
    - backend/ranker/evals/ranking_eval.py
    - backend/ranker/cli.py
    - backend/config/ranking.yaml
key-decisions:
  - "MMR is on at lambda 0.8: the written rule passed, although the measured diversity gain is close to nothing"
  - "The feedback vector stays on at weight 0.05: no measured harm, simulated evidence only"
requirements-completed: []
completed: 2026-12-24
---

# Phase 6 Plan 04: Diversity and Feedback, Measured Summary

**MMR at lambda 0.8 and the feedback vector both passed the rule written before the run, so both are on. The measured diversity gain is close to nothing, and the feedback evidence is simulated.**

By the plan's rules RANK-10 and RANK-09 can close. The orchestrator marks requirements.

## Commits

| Task | Commits |
|---|---|
| 1. MMR on both paths | `3466d43` (failing tests), `55a4c23` |
| 2. Evaluation and rule | `8067130` |
| 3. Run, decide, report | `5a9434f` |

## Results

One run, frozen snapshot `b8426bcf…`, real embedding model, no LLM calls. AI models graded the jobs. Intervals are 95% paired bootstrap intervals.

| Comparison | Before | After | Change | Interval |
|---|---:|---:|---:|---:|
| MMR, guest nDCG@10 (12 personas) | 0.5781 | 0.5692 | -0.0089 | -0.0416 to +0.0130 |
| MMR, guest similarity, top 10 | 0.7356 | 0.7344 | -0.0012 | -0.0026 to 0.0000 |
| MMR, personal nDCG@10 (12 personas) | 0.4814 | 0.4806 | -0.0008 | -0.0083 to +0.0063 |
| MMR, personal similarity, top 10 | 0.7361 | 0.7355 | -0.0006 | -0.0019 to 0.0000 |
| Vector, one save (5 personas, simulated) | 0.6263 | 0.6499 | +0.0236 | +0.0021 to +0.0525 |
| Vector, one save and one skip (5 personas, simulated) | 0.6434 | 0.6551 | +0.0117 | -0.0331 to +0.0590 |

| Rule | Result |
|---|---|
| Guest nDCG@10 drop at most 0.02 | Passed |
| Personal nDCG@10 drop at most 0.02 | Passed |
| Guest gate against the unedited baseline | Passed, drop 0.0089, in the run and with the final config |
| Similarity falls on both surfaces | Passed, by very little |
| Feedback change no worse than -0.02, both variants | Passed |

**Latency:** guest search took 2.7 ms longer (median of 680 pairs, development machine under load). p50 went from 19.2 to 21.6 ms and p95 from 31.0 to 33.7 ms.

## Checks

| Check | Result |
|---|---|
| Plan's verify commands | All pass |
| Full backend suite, 17 parts | 2,139 passed, 1 skipped, all exit codes 0 |
| ruff, format, pyright | Clean |

## Deviations from Plan

1. `ranking_eval.py` stores each persona's top 10 IDs. The similarity and company counts need them.
2. `sql.py` holds the decoder for the vector column, now shared by the guest and personal paths.
3. The command also writes `feedback.md`, so its simulated-evidence paragraph cannot be forgotten.
4. Two points the plan left open were settled before the run, in the stricter direction: similarity must fall on both surfaces, and both feedback variants must pass.
5. After the run, only the explanatory notes in the generator of `diversity.md` changed. The page was rebuilt from the stored JSON, without a second measurement.

## For the owner and later plans

- **The gate has 0.0111 of its 0.02 left.** The baseline is unchanged at 0.5781.
- **One persona (p11) lost 0.17 nDCG@10 for guests**, and the mean reciprocal rank of the first grade 3 job fell from 0.050 to 0.029 (only five pairs have grade 3).
- **Existing gap, not changed:** for a user without a profile who told the chat what to avoid, `search()` moves avoided jobs last after the company cap. That can bring a third job of one company into the top 10. Found by reading, not reproduced.

## Not proven

- That MMR helps on real near-duplicates. The snapshot has none above 0.97 cosine, so only synthetic tests show it.
- That users benefit from the feedback vector. That needs Phase 8 click data.
- The effect of MMR and the feedback vector together. They were measured separately.
- Latency on the production VM, or in the personal path.

## Self-Check: PASSED
