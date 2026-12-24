# ADR 0007: MMR diversity and the feedback vector

- Status: accepted by the written rule (2026-12-24, plan 06-04). The owner approved the launch plan that keeps the deviations below.
- Evidence: `docs/evals/diversity.md`, `docs/evals/feedback.md`, `docs/evals/diversity.json`

## Decision

| Setting in `ranking.yaml` | Value | Why |
|---|---|---|
| `diversity.mmr_lambda` | 0.8 (on) | The rule passed. The measured gain in diversity is close to nothing |
| `diversity.mmr_window` | 50 | Fixed in the design |
| `use_feedback_vector` | true | The rule passed |
| `weights.feedback` | 0.05 | Unchanged |

## How it works

**Order of steps:** score, LLM rerank of the top 20 (off by default), blend, MMR over the top 50, company cap, store. The cap runs last, so at most two jobs per company stay in the top 10 when enough other companies are available. Scores and evidence are not changed. The stored position is the final order.

**MMR:** repeatedly take the job with the highest `λ · score − (1 − λ) · max cosine to the jobs already taken`. Scores are min-max scaled within the window. A job without an embedding counts as unlike everything. With λ = 1 the order is exactly the old one.

**Feedback vector:** `normalize(0.6 · mean(saved) − 0.3 · mean(skipped))`, using the newest 50 of each, weighted by `0.97 ^ days`. It acts only through the `feedback` feature, never in retrieval.

## The rule, written before the run

It is in the docstring of `backend/ranker/evals/diversity_eval.py`, committed in `8067130` before any run on the snapshot.

- **MMR** goes on only if, against λ = 1, nDCG@10 drops by at most 0.02 for guests and on the personal pools, the guest gate passes against the unedited `evals/baseline.json`, and similarity in the top 10 falls on both.
- **The vector** stays on only if the mean leave-one-out change is no worse than −0.02, with one save and with one save plus one skip.

Two details were not in the plan and were settled before the run, in the stricter direction: similarity must fall on both surfaces, and both feedback variants must pass.

There was one run, at λ = 0.8. No other value was tried.

## Results

AI models graded the jobs; no person did. Intervals are 95% paired bootstrap intervals over personas. An interval that contains zero means no measured gain or loss.

| Comparison | Before | After | Change | 95% interval |
|---|---:|---:|---:|---:|
| MMR, guest nDCG@10 (12 personas) | 0.5781 | 0.5692 | −0.0089 | −0.0416 to +0.0130 |
| MMR, guest similarity in the top 10 | 0.7356 | 0.7344 | −0.0012 | −0.0026 to 0.0000 |
| MMR, personal nDCG@10 (12 personas) | 0.4814 | 0.4806 | −0.0008 | −0.0083 to +0.0063 |
| MMR, personal similarity in the top 10 | 0.7361 | 0.7355 | −0.0006 | −0.0019 to 0.0000 |
| Vector, one save, nDCG@10 (5 personas) | 0.6263 | 0.6499 | +0.0236 | +0.0021 to +0.0525 |
| Vector, one save and one skip (5 personas) | 0.6434 | 0.6551 | +0.0117 | −0.0331 to +0.0590 |

The guest gate passed at 0.5692 against 0.5781, both in the run and again with the final config.

## What this does and does not show

- **MMR has no measured diversity benefit here.** Both similarity intervals reach zero. The top 10 changed its set of jobs for three guest personas (p06, p09, p11) and one personal one (p01). The rule asked only for a fall, not for a fall of a useful size.
- **MMR may cost relevance.** One persona (p11) fell from 0.72 to 0.56. The guest mean reciprocal rank of the first grade 3 job fell from 0.050 to 0.029, but only five pairs have grade 3.
- **The snapshot cannot show MMR's main purpose.** Pairs above 0.97 cosine were removed when it was made. That MMR separates copies of one posting is shown only by synthetic tests (`backend/tests/test_mmr.py`).
- **The feedback result is simulated.** The saves come from AI grades on five personas. The interval for one save excludes zero, but five personas are too few to rely on, and jobs that a model graded alike also tend to have similar embeddings. One persona (p02) fell by 0.064 with a save and a skip.
- **The two were measured separately.** The feedback test ran without MMR, so the combination now shipped has no number of its own.

## Deviations from SPEC 10.4

Kept with the owner's approval of the launch plan on 2026-12-24.

1. **No profile vector in the formula.** On the feed, `sem` already scores the profile vector, so it would count twice. On a typed search `sem` scores the query, so the reason is different: the feature would measure likeness to the profile and stop being neutral before any save or skip.
2. **Only `not_interested` skips enter the vector.** Skips for level, location and stack act through avoid sets, and `job_closed` says nothing about taste.
3. **Thumbs are not used.** No UI sends them and there is no undo.
4. **Known limit.** A `too_senior` skip on a job with unknown level, `wrong_location` on a job with no city, or `wrong_stack` on a job with no skills records nothing. It hides that job and changes nothing else.

## Consequences

- **The gate has less room.** The baseline stays at 0.5781, so 0.0111 of the allowed 0.02 drop is left for later ranking changes.
- **Cost.** On the 1,692-job snapshot, guest search took 2.7 ms longer (median of 680 pairs on a shared development machine): p50 19.2 to 21.6 ms, p95 31.0 to 33.7 ms. Guest search now reads the embeddings of its candidates. This was not measured on the production VM; 06-10 load-tests it.
- **Replaying the ablation gives slightly different rows.** `ranker eval ablation` uses the live config, so its feature rows now include MMR. `docs/evals/ablation.md` records the original run.
- **To switch either off:** set `mmr_lambda: 1.0` or `use_feedback_vector: false`. Do not set `weights.feedback` to 0. Skips for level, location and stack act through the same feature and would stop working.
- **Revisit** with Phase 8 click data, or with a snapshot that keeps near-duplicates.
