---
phase: 04-profiles-ranking-personalised-feed
plan: "06"
status: complete
requirements: [RANK-03, RANK-04, RANK-05, SEC-06, RANK-06]
requirements-completed: [RANK-03, RANK-04, RANK-05, SEC-06, RANK-06]
completed: 2026-12-21
---

# Guest reranking and spending controls

The gateway counts pending reservations, settled calls and anonymous monthly spend under the existing advisory lock. Guest scoring stops at 80% and all provider calls stop at 100%. Migration 0011 adds llm_monthly_spend for the deletion flow. Group deleted records by UTC month and transfer costs in the same transaction as deletion under advisory lock 727275.

The optional service takes already filtered jobs in feature order and sanitized profile fields. It scores up to 20 candidates, validates exact IDs before writing scores, and discards partial results on failure. The cache protocol maps job IDs to SHA-256 digests and integer scores under an explicit owner. Persistent storage follows in 04-07. Pass the job content hash in each job and pass the result scores to RankUser.relevance.

Per the approved benchmark decision, scoring defaults off and the optional path has a 2.8 second timeout. Disabled scoring returns empty scores without marking the request degraded. Failures return empty scores with degraded true. Existing deterministic explanations remain authoritative. No Jev scoring or separate reason requests were enabled. Ranking YAML already controls opt-in, so no duplicate environment setting was added.

## Verification

- 48 reranking, gateway and profile ranking tests passed, including a held pending reservation, 79/80/100 percent boundaries, guest isolation, one edited job, malformed output and timeout.
- 26 migration, Jev and benchmark tests passed. Alembic reported 0011 as the sole head. Targeted Ruff and Pyright checks passed.
- No live provider calls. The phase executor handles repository-wide gates.
