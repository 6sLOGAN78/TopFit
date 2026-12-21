---
phase: 04-profiles-ranking-personalised-feed
plan: "04"
status: complete
requirements: [RANK-03, RANK-05]
completed: 2026-12-21
---
# Scoring contract and live benchmark

Added strict score validation, exact batch ID checks and a bounded synthetic gateway probe. The benchmark disables provider retries to respect the call ceiling. Dry mode requires no credentials. 28 benchmark and OpenRouter tests passed, one deselected. Ruff and targeted Pyright passed.

[Gateway evidence](../../../docs/evals/rerank-bench.md) shows 16 successful calls and 4.39 s top-20 p95. The temporary CLI output was lost, so only gateway timings are reported. The owner approved disabled-by-default reranking and opt-in use with deterministic fallback. No additional calls are authorized by the original cap.
