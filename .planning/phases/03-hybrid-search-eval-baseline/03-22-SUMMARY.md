---
phase: 03-hybrid-search-eval-baseline
plan: "22"
status: complete
completed: 2026-12-21
requirements: [EVAL-02]
requirements-completed: [EVAL-02]
---

# Accepted AI review and agreement

The owner explicitly accepted AI ratings in place of human review for Phase 3 on 2026-12-21. This supersedes the original D-14 checkpoint. Zero human reviews are recorded. Model agreement does not establish human preference.

All 49 Codex ratings matched the seeded sample (20% of 243, seed 7). The original Haiku grades remain intact. Accepted reviews change 22 effective scores. A future human grade has priority. Run `uv run ranker eval agreement --ai` from backend for exact agreement of 55.1%, within-one agreement of 98.0%, and quadratic and linear weighted kappa of 0.5524 and 0.4059. The default command reports human reviews only.

On the verified frozen snapshot, pre-optimization SQL and the current implementation both measured 0.602996 with original labels and 0.578058 with accepted labels. The new reference comes from the original SQL implementation. Each of the four variants reproduced the same full report across implementations. Two local gate runs passed with zero drop. The 0.03 negative control exited 1 as required. All 50 evaluation tests passed.

See [ranking results](../../../docs/evals/ranking.md), [accepted judgments](../../../evals/data/judgments.jsonl) and [baseline](../../../evals/baseline.json). Public revision 9988eb6 includes the evaluation changes.
