---
phase: 04-profiles-ranking-personalised-feed
plan: "01"
status: complete
completed: 2026-12-21
requirements: [SEC-01, SEC-03]
requirements-completed: [SEC-01, SEC-03]
---

# Guest sessions and browser protections

Migration 0009 follows the existing 0008 head and creates guest users with expiring, revocable sessions. The ping and quota cookies retain their separate roles. The API exposes require_user and optional_user in ranker.api.auth. Both resolve the guest UUID from rk_session.

POST /api/auth/guest takes the configured Origin and X-Guest-Bootstrap set to 1. GET /api/auth/me returns the same user and CSRF token. The generated client receives its credentials and write interceptor in web/src/lib/session.ts. Browser writes require Origin and X-CSRF-Token. The ingestion route authenticates with X-Admin-Token independently. Production uses the Caddy hostname unless WEB_ORIGIN overrides it. Development defaults to http://localhost:3000.

## Verification

- 20 targeted backend tests passed across guest auth, session ping, admin ingestion, environment documentation and the OpenAPI contract. Targeted Pyright and Ruff checks passed. Regenerated OpenAPI and TypeScript bindings.
- Web lint, format, typecheck, build and 39 Vitest tests passed. Headless Chromium loaded the local production build without CSP errors. Two separate HTML requests had distinct CSP nonces and all 13 scripts on each response matched their nonce.
- The browser smoke used the web server alone. API checks ran against migrated test Postgres. Deployment and the full phase gates are outside this local increment.
