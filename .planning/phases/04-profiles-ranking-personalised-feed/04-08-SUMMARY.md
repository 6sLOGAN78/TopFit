---
phase: 04-profiles-ranking-personalised-feed
plan: "08"
status: complete
completed: 2026-12-22
requirements-completed: [FND-08, RANK-01, RANK-02, RANK-03, RANK-04, RANK-05, RANK-06, RANK-07, RANK-08, SEC-06]
---
# Personalised search and recommendations

Search and feed share retrieval and scoring. The feed retrieves by approved profile vector and target roles plus eight skills. Both routes batch title embeddings and use the same feature scorer, optional owner-scoped cached reranker and company cap. Stored evidence preserves the original positions across interaction gaps. Signed pages reject a different owner, surface or profile version.

93 focused search and ranking tests passed. After review, 28 tests covering feed, ranking and guest journeys passed. Three web contract tests passed. The Phase 3 frozen guest baseline remained 0.5780580004105417. Public title embeddings are cached. Private role inputs stay request-local to avoid retaining personal text after erasure. Live scoring remains disabled by owner decision.
