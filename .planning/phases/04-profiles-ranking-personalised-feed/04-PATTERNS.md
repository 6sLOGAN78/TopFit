# Integration map

| Change | Read first | Preserve |
|---|---|---|
| Guest boundary | backend/ranker/api/session.py, search/ratelimit.py, main.py | Distinct signing salts, /api cookie path, request IDs and rate limits |
| Persistence | backend/migrations/versions/0006_search.py, 0007_rate_limits.py | Alembic SQL, downgrade, nullable historical rows |
| Extraction | backend/ranker/ingest/skills.py, llm/client.py | Canonical taxonomy and gateway reservations |
| Ranking | backend/ranker/search/{service,sql,rank,config,models}.py | Signed paging, guest fixtures, exact eval mode and version fingerprints |
| Trials | backend/ranker/evals/{ranking_eval,metrics,grading}.py | Snapshot IDs, independent judgments and deterministic seeds |
| UI | web/AGENTS.md, web/src/components/search/, web/openapi-ts.config.ts | Read installed Next guides first. Regenerate client and validators from docs/openapi.json |
