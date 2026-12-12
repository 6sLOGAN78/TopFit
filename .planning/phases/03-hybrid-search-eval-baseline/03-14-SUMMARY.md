---
phase: 03-hybrid-search-eval-baseline
plan: 14
status: complete-with-gap
completed: 2026-12-12
requirements: [EVAL-02, EVAL-03, EVAL-08, SRCH-06]
---

# 03-14 Summary: agreement check, guest weights, baseline, ranking and query-parse evals

## What was done
- **Guest weights (D-12).** Four candidate configs were compared on the frozen snapshot (`evals/configs/`).
  - The winner is signals-light: ranking.yaml v3, pipeline `6b872593cae6`. It is now in production.
  - The comparison is in ADR 0005.
  - nDCG@10: hybrid 0.638, signals-light 0.603, v2 signals 0.562.
- **Baseline (EVAL-08).** `evals/baseline.json` holds:
  - nDCG@10 0.603, Recall@50 0.956, MRR 0.052, P@5 0.183
  - the pipeline version and the snapshot sha
  - The eval gate ran twice locally with identical metrics and passed.
- **Ranking eval (EVAL-03).** `docs/evals/ranking.md` covers lex, vec, hybrid and hybrid+signals with bootstrap 95% CIs and notes the wide intervals at 12 personas.
- **Query-parse eval (D-17).** `docs/evals/query-parse.md` compares:
  - rules: 79.2% exact
  - Haiku: 94.3%, p95 2.8 s, $0.15/1k
  - Jev: 88.7%, p95 4.1 s, $0.99/1k
  - ADR 0006 records that Jev stays off.
  - Owner decision: the parse fallback timeout was raised from 1.2 s to 3 s (commit 810a84e), because 1.2 s cancelled 52 of 53 Haiku calls.
- **Agreement (EVAL-02), deviation.**
  - The owner's first blind pass recorded grade 3 for all 29 pairs it covered, including clear mismatches. With the owner's agreement it was reset and not used.
  - At the owner's request, the seeded 20% sample (49 pairs, seed 7) was then re-graded blind by `anthropic/claude-opus-5-5`.
  - Results: exact 75.5%, within-1 100%, quadratic kappa 0.78, linear kappa 0.68.
  - The grades are stored separately in `evals/data/second_grader.jsonl`. `judgments.jsonl` is unchanged, and no grade overrides Haiku.

## Gap
- **No human agreement measurement yet.** The must-have says "the owner blind re-graded about 20%". A second model is not a human, so EVAL-02 and D-14 stay partly open.
- **To close it:** run `ranker eval review --blind --fraction 0.2 --seed 7` and then `ranker eval agreement`, and replace the second-model section.

## Not done here
- The CI `eval-gate` skips until the owner adds the `EVAL_DATA_TOKEN` Actions secret.
