---
phase: 03-hybrid-search-eval-baseline
plan: 19
status: complete-with-gap
completed: 2026-12-20
requirements: [SRCH-06]
---

# Retrieval decision

[Measurements](bench/local-after/NOTES.md) in b5e57d6 used the same 46,000 jobs and four five-minute HTTP runs. 4b60c9c kept exact retrieval. HNSW city SQL p95 improved 21.5%, but mean recall was only 71–78.6% across cells. Broad lexical queries still scan sequentially. Exact HTTP p95 reached 499.16 ms at 1 rps and 22,650.32 ms at 20 offered rps with 0.061% failed and 4,361 iterations dropped. SRCH-06 remains unmet.

16/326 queries triggered fallback offline before cache lookup. Scope awaits plan 20. The backend suite passed 1,182 with two deselected. EVAL-02 still needs owner blind grading and agreement. EVAL-08 needs the owner's EVAL_DATA_TOKEN Actions secret and a verified CI run.
