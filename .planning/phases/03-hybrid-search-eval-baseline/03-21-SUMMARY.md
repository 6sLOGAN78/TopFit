---
phase: 03-hybrid-search-eval-baseline
plan: "21"
status: complete
completed: 2026-12-20
requirements: [SRCH-06]
requirements-completed: [SRCH-06]
---

# Exact search at sustained load

The [benchmark](bench/local-retrieval/NOTES.md) passed at 1 and 20 requests/s on 46,000 synthetic jobs. HTTP p95 was 45.98 and 55.74 ms respectively. All 6,301 requests completed with zero HTTP failures. The fake fallback degraded 25 responses. Model misses remain separate. The owner-approved conditional counts still apply below 20 results.

- f514c06 added generation invalidation and SQL parity tests. 68966bb added lexical postings. b01ee48 integrated candidate pruning into HTTP and evaluation. f076f9f added memory guards and worker freshness tests. 8b2ea07 documented the rollback switch.
- Before optimization, the broad hybrid statement took 559.52 ms. A differential test caught an approximate-index shortcut after pruning. Exact planner settings restored parity. PostgreSQL remains authoritative. See [ADR 0004](../../../docs/decisions/0004-vector-search-mode.md) for fallback and VM follow-up.
- Two candidate runs matched the original frozen ranking report at nDCG@10 of 0.6029956401440613. No baseline edits. The full backend suite passed 1,207 tests with two deselected. Ruff, Pyright, OpenAPI and the migration round trip passed.

The API was stopped after measurement. The isolated database remains available for the blind review. Plans 03-22 and 03-23 have separate human checkpoints.
