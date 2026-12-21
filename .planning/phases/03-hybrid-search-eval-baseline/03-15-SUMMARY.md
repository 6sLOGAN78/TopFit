---
phase: 03-hybrid-search-eval-baseline
plan: 15
status: complete
completed: 2026-12-20
requirements: [SRCH-05]
---

# Job type and posting date filters

- ef30720 added bounded request parameters, the exported contract and bound SQL in both retrieval legs and set-aside counts. Unknown job types stay eligible. Missing posting dates use first seen.
- ec8c84e added rules, labels, explicit precedence and guarded model suggestions. Only a job-type hint in the submitted fragment permits a model suggestion.
- Recency uses rules only. The fallback schema and prompt version are unchanged. Consumed terms leave the residue, so some queries now skip fallback or use a different fragment and cache key. Earlier cache entries for those fragments may go unused. Plan 19 measures the trigger rate.

All 21 new cases failed before implementation. The focused suite passed 116 tests. The backend suite passed 1,167 with two deselected. Ruff lint and format, Pyright and the OpenAPI drift check passed. Web integration is tracked in plan 17.
