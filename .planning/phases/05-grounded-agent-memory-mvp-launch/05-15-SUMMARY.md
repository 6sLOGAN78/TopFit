---
phase: 05-grounded-agent-memory-mvp-launch
plan: "15"
subsystem: observability
tags: [sentry, nextjs, privacy, csp, ops]
requires: ["05-09"]
provides:
  - "Scrubbed Sentry for the browser and the Next server, inert without NEXT_PUBLIC_SENTRY_DSN"
  - "Same-origin tunnel POST /monitoring that forwards only the envelope"
  - "NEXT_PUBLIC_SENTRY_DSN build arg in web/Dockerfile, fed by CI from a secret"
affects: ["05-12"]
tech-stack:
  added: ["@sentry/nextjs ~11.29.0"]
  patterns: ["Events rebuilt from an allow-list; exception messages never sent"]
key-files:
  created:
    - web/src/lib/monitoring.ts
    - web/src/lib/monitoring.test.ts
    - web/src/instrumentation-client.ts
    - web/src/instrumentation.ts
    - web/src/app/monitoring/route.ts
  modified:
    - web/next.config.ts
    - web/package.json
    - web/package-lock.json
    - web/Dockerfile
    - .github/workflows/ci.yml
    - docs/operations/monitoring.md
key-decisions:
  - "No exception message reaches Sentry; only type and script frames, matching the backend."
  - "Own /monitoring route instead of the SDK's tunnelRoute, which forwards visitor headers."
requirements-completed: []
completed: 2026-12-22
---

# Phase 5 Plan 15: Scrubbed Next.js Sentry Summary

Browser and Next server errors reach Sentry as type and stack frames only, the browser's through a
same-origin `/monitoring` route, with `web/src/proxy.ts` unchanged. OPS-05 stays open until the owner
setup at 05-12.

## Commits

| Commit | Content |
|--------|---------|
| 6addf9f | Failing canary and wiring tests (RED) |
| e971b50 | Task 1: Sentry client and server, scrubber, tunnel route |
| 7434fcf | Task 2: Dockerfile build arg, CI build arg, runbook line |

## Deviations from Plan

**1. [Rule 2 - Privacy] Own tunnel route instead of `tunnelRoute`**
- Issue: a local run with `tunnelRoute: "/monitoring"` showed the ingest receiving the browser's
  `user-agent`, `sec-ch-ua*` and `referer` headers. The SDK source also forwards `x-forwarded-for` as
  `X-Sentry-Forwarded-For`, which Caddy would set in production. The option is deprecated in 11.x.
- Fix: `web/src/app/monitoring/route.ts` passes `handleTunnelRequest` a new request holding only the
  envelope. It returns 404 without a DSN and 413 above 200 kB. The browser init sets
  `tunnel: "/monitoring"`.
- The plan's acceptance grep for `tunnelRoute: "/monitoring"` therefore does not pass, on purpose.

**2. [Rule 2 - Privacy] No exception messages, and forged frames dropped**
- The plan allowed a truncated message; the task instruction forbids any. Stack strings start with the
  message, so a message line beginning with "at " can parse as a frame. Only script frames with a line
  number, whose base file name is in no message, are kept.
- The event is rebuilt from an allow-list, as in the backend.

**3. [Rule 3] Sentry 11 API differences**
- `withSentryConfig` comes from `@sentry/nextjs/config`.
- `sendDefaultPii` no longer exists; every `dataCollection` category is set off.
- `tracesSampleRate` is omitted, not 0, so an incoming sampled trace header cannot enable tracing.
  `traceLifecycle: "static"` makes `beforeSendTransaction` apply.

**4. [Rule 2] Server request errors** are captured through `onRequestError`.

**5. Files outside the plan's list:** `web/src/lib/monitoring.ts` (shared scrubber, so the server does
not import the client file and run its init), the route handler, and `docs/operations/monitoring.md`
(it pointed to a web test page that does not exist).

## Verification

- `vitest run`: 69 passed (9 files). `lint`, `format:check`, `typecheck`: clean.
  `npm run build` with no DSN and no auth token: succeeded. `gen:api` left no diff.
- `web/src/proxy.ts` unchanged; a test asserts production `connect-src` is exactly `'self'`.
- Local end-to-end (throwaway, not committed): standalone build, headless Chrome, a fake ingest on
  localhost as the DSN, and a temporary failing route.
  - With a DSN: 3 browser events through `/monitoring` and 1 server event, all of item type `event`.
    No canary in any body or header, no CSP violation, no visitor header at the ingest.
  - Without a DSN: no ingest request and `/monitoring` returned 404.
- `docker build web` without the build arg: succeeded; the container served `/` 200 and
  `/monitoring` 404.
- `npm audit`: 10 findings, the same packages before and after adding the SDK.

## Unresolved Gates

- Owner, 05-12: create the web DSN and the `NEXT_PUBLIC_SENTRY_DSN` Actions secret, rebuild the image,
  and confirm receipt. No real DSN or Sentry account was used.
- Not proven: a real Sentry ingest, the path through Caddy, and the CI build with the secret set.
- Source maps are not uploaded, so production frames are minified.
- `/monitoring` has no rate limit; it forwards only to our own DSN, which is public anyway.

## Observed, Not Changed

Next's own server log prints an unhandled error's full message to container stdout
(`⨯ Error: <message>`). This is framework logging, not Sentry, and it predates this plan.

## Known Stubs

None.

## Self-Check: PASSED

The five created files exist, and commits 6addf9f, e971b50 and 7434fcf are in the log.
