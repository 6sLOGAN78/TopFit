---
phase: 04-profiles-ranking-personalised-feed
plan: "10"
subsystem: evals
tags: [ranking, evaluation, ablation]
requires: [04-03, 04-04, 04-08]
provides: [Offline seven-stage comparison, persona-grouped tuning]
requirements-completed: [RANK-11, EVAL-04]
completed: 2026-12-22
---

# Phase 4 Plan 10 Summary

The owner accepted the AI evaluation and retained the original weights with live reranking disabled. The [comparison](../../../docs/evals/ablation.md) covers all 243 blind Codex judgments, with zero human reviews, across twelve eligible personas. The empty thirteenth pool was skipped. Fold sizes range from 1 to 43 jobs with eleven training personas each. Six contribute to recall.

Feature nDCG@10 was 0.4814 and tuning yielded 0.4695. Cached reranking reached 0.5295 and simulated saved-job feedback reached 0.5418. The overlapping intervals and small pools limit conclusions. Jev remains skipped pending entitlement, model and price verification.

The durable scores survived the interruption. The resumed run added five successful requests, bringing the total to 19 successful calls and one failure. Recorded spend was USD 0.004339. The successful-call p95 of 3.263 seconds exceeded the 2.8 second deadline. No provider is required for replay.

Both the tuning and ablation runs reproduced their outputs byte for byte on the frozen snapshot. Six ablation tests passed. Ruff and Pyright passed for the evaluation modules and tests. Full project checks belong to 04-13. The Phase 3 baseline and guest defaults are unchanged.
