---
phase: 03-hybrid-search-eval-baseline
plan: 18
status: complete
completed: 2026-12-20
requirements: [SRCH-06]
---

# Index access and parser telemetry

460f297 moved tsquery construction to one PostgreSQL lookup, reused the bound results for retrieval and counts, and retained exact tie-breaking. HNSW now orders by distance inside the limit. Review found that an incremental sort can trust distance ordering and only sort ties. The follow-up therefore uses strict iterative ordering for HNSW. Exact mode, scoring and weights are unchanged. 061fb01 logs model outcomes and parse time and adds offline trigger analysis. The timeout stays at 3 seconds.

The city-filtered spot check on 46,000 jobs took 230.17 ms exact (two sequential scans) and 303.57 ms HNSW (lexical sequential scan and jobs_embedding_hnsw index scan). These are individual plans. See local-after/NOTES.md for the full distribution and match counts. Broad lexical matches can favor sequential scans. No ranking changes were made to force GIN.

The original lexical statement and new query produced identical results on the test corpus. Capability tests disable alternative planner paths locally, including explicit sorts for the small HNSW fixture. Normal benchmarks leave these options alone. An initial full run exposed three planner-dependent failures. With current statistics and controlled alternatives the full suite passed 1,182 tests, two deselected. Ruff and Pyright passed. No private snapshot rerun.
