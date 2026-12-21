---
phase: 03-hybrid-search-eval-baseline
plan: 17
status: complete
completed: 2026-12-20
requirements: [SRCH-05]
---

# Web job type and recency controls

3910242 regenerated the API types and added validated URL serialization, explicit filter state and shared set-aside and relaxation labels. The empty search page state also needed the two new defaults. 2c57d74 added both editors and updated the UI contract. Existing components consume the shared labels. Nonstandard parsed windows remain selectable.

The two new test cases failed before implementation. Regeneration produced no further diff. All 39 web tests, typecheck, ESLint, Prettier and the production build passed.
