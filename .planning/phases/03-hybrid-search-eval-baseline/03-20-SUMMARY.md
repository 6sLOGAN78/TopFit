---
phase: 03-hybrid-search-eval-baseline
plan: 20
status: complete-with-gap
completed: 2026-12-20
requirements: [UI-06, SRCH-06]
---

# Conditional counts and latency scope

c68d0d0 and 767ff89 measured the cost of always computing excluded-job counts. [Both windows missed the gate](bench/local-setaside/NOTES.md). At an offered 20 requests/s, always counting over 200 jobs produced a 45.55 s HTTP p95 with 54.24% failures. Counting over 100 produced 45.46 s with 55.18% failures.

The owner accepted conditional counts on 2026-12-20 (f8f8bb5, d922c52). UI-06 has a recorded override. Counts and relaxation suggestions still appear only below 20 fused candidates. No production configuration changed.

The owner also confirmed the 300 ms p95 target applies to searches requiring no model call. Model cache misses are reported separately. SRCH-06 remains unmet with conditional counts at 499.16 ms p95 under light load and 22.65 s at 20 offered requests/s.

All nine set-aside tests passed. The final backend run passed 1,182 tests with two deselected. Documentation and owner decision checks passed.
