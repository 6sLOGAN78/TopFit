# Integration map

| Area | Read before implementation | Contract |
|---|---|---|
| Phase 4 handoff | 04-05, 04-07, 04-08, 04-09 and 04-13 summaries when available | Resolve actual services, generated contracts and guest boundaries before editing |
| Model access | backend/ranker/llm/client.py and llm/providers/anthropic.py | Extend reservation, accounting, cancellation and fake provider support |
| Work queue | backend/ranker/tasks/queue.py, handlers.py and consumer.py | Existing durable retries with source IDs and idempotent handlers |
| API | backend/ranker/main.py, api/__init__.py and openapi_export.py | Mount once at /api, export schema then regenerate web/src/lib/api |
| Browser | web/AGENTS.md, web/src/app/providers.tsx and components/search/job-card.tsx | Read installed Next guides. Reuse query cache, credentialed wrapper and cards |
| Deployment | deploy/Caddyfile, smoke.sh and backend/ranker/api/health.py | Preserve flush behavior, smoke test public /api/healthz |
