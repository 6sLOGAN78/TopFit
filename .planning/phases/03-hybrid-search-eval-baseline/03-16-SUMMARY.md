---
phase: 03-hybrid-search-eval-baseline
plan: 16
status: complete
completed: 2026-12-20
requirements: [SRCH-06]
---

# Baseline on 46,000 synthetic jobs

3b1a967 added the isolated local stack, deterministic generator, recall comparison and environment capture. Seven benchmark tests passed, as did Compose validation, shell syntax, Ruff and Pyright.

[Baseline measurements](bench/local-before/NOTES.md) show the VM problem also occurs locally. Exact cold HTTP achieved 5.24 rps and p95 22.85 seconds. Threshold failure is a measured result. The standalone vector leg already uses HNSW in some cells. The hybrid plan needs separate inspection. The synthetic data and workstation CPU limit comparisons to the VM. The local database remains available for plans 18–20.
