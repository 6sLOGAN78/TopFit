---
phase: 05-grounded-agent-memory-mvp-launch
plan: "09"
subsystem: observability
tags: [sentry, monitoring, privacy, ops]
requires: ["05-00"]
provides:
  - "init_sentry(settings, component) and scrub_event(event, hint) in ranker/observability.py"
  - "docs/operations/monitoring.md runbook"
affects: ["05-12", "05-15"]
tech-stack:
  added: ["sentry-sdk[fastapi]>=2.75,<3 (locked 2.78.0)"]
  patterns: ["Error events rebuilt from an allow-list; exception messages never sent"]
key-files:
  created:
    - backend/tests/test_monitoring.py
    - docs/operations/monitoring.md
  modified:
    - backend/ranker/observability.py
    - backend/ranker/settings.py
    - backend/ranker/main.py
    - backend/ranker/worker/__main__.py
    - backend/ranker/tasks/consumer.py
    - backend/pyproject.toml
    - backend/uv.lock
    - .env.example
key-decisions:
  - "No exception message reaches Sentry; only type, module and frames. No allowlist of exception classes."
  - "Sentry integrations are explicit (Starlette and Logging); auto-enabling is off."
requirements-completed: []
completed: 2026-12-22
---

# Phase 5 Plan 09: Scrubbed Sentry and Monitoring Runbook Summary

Sentry error reporting for the API and worker that stays inert without `SENTRY_DSN` and rebuilds every
event from an allow-list, plus the monitoring runbook. OPS-05 is not yet complete: the owner-only setup
happens at the 05-12 checkpoint.

## Commits

| Commit | Content |
|--------|---------|
| 382e7b0 | Task 1: scrubbed Sentry for API and worker, settings, dependency, tests |
| 13b66e9 | Task 2: `.env.example` entries and monitoring runbook |
| bfffcd2 | Fix: exception messages removed from events, explicit integrations, canary tests |
| 9bf2fba | Fix: runbook commands matched to the production image and compose file |

## Deviations from Plan

**1. [Rule 2 - Privacy] Exception messages are not sent at all** (bfffcd2)
- Found by: security review (MEDIUM, sensitive-data exposure), relayed by the coordinator.
- Issue: the plan asked for a sanitised message truncated to 200 characters. Pattern masking missed
  Bearer tokens, quoted JSON keys, pydantic `ValidationError` input and psycopg `DETAIL: Key (...)` text.
- Fix: `scrub_event` drops the message and keeps exception type, module and frames. No allowlist.
- Tests: canaries for all four cases, checked against the `scrub_event` output.

**2. [Rule 1 - Bug] Explicit integration set** (bfffcd2)
- Issue: after the tests initialised Sentry with auto-enabled integrations, later upload tests in
  `test_profile_api.py` failed on an unclosed `SpooledTemporaryFile`. Isolated experiments pointed to
  `FastApiIntegration`.
- Fix: `auto_enabling_integrations=False`, and `FastApiIntegration` (named in the first version) removed.
  `StarletteIntegration` still gives the route template (tested). The test fixture resets Sentry with
  integrations off.
- Not established: whether this would leak upload files in production.

**3. [Rule 2] Worker task failures are captured** (382e7b0)
- `tasks/consumer.py` catches handler errors, so they would never reach Sentry. Added
  `capture_exception`, a no-op without a DSN. The file was not in the plan's list.

**4. [Rule 3] Pytest warning filter** (382e7b0)
- sentry-sdk 2.78 deprecates `send_default_pii`, and the suite treats warnings as errors. Kept
  `send_default_pii=False` as the plan requires and ignored that one warning in `pyproject.toml`.
  A future move to `data_collection` is open.

**5. [Rule 1] Runbook commands** (9bf2fba)
- The first version used `uv run` inside the container, which the runtime image does not have, and
  omitted `-f compose.prod.yaml`. The corrected command has not been run on the server.

## Verification

- `tests/test_monitoring.py`, `test_env_example.py`, `test_health.py`: 14 passed; monitoring tests
  re-run after 9bf2fba: 9 passed.
- `ruff check`, `ruff format --check`: clean. `pyright` (backend): 0 errors.
- Full backend suite on bfffcd2: 1311 passed, 2 failed, 2 deselected. Both failures were
  `test_worker.py::test_worker_heartbeats_and_exits_cleanly`; the file passed (2 passed) when run alone.
  They look load or timing related, but the cause was not established.
- `make typecheck`: the web half could not run (`next` not installed in this worktree). No web files changed.
- Acceptance greps: dependency pin 1, `send_default_pii=False` 1, `NEXT_PUBLIC_SENTRY_DSN` 1,
  `SENTRY_DSN=` 1, four pending rows.

## TDD Gate Compliance

Tests for Task 1 were written before the implementation but committed with it, and were not run to fail
first. There is no separate `test(...)` commit.

## Unresolved Gates (owner, 05-12 checkpoint)

- Sentry API/worker DSN and web DSN; set `SENTRY_ENVIRONMENT=production` with them.
- Uptime monitor on `/api/healthz` and the alert contact.
- Synthetic error receipt confirmed in Sentry. No real DSN was created or used.

## Known Stubs

None.

## Self-Check: PASSED

`backend/tests/test_monitoring.py`, `docs/operations/monitoring.md` and commits 382e7b0, 13b66e9,
bfffcd2 and 9bf2fba exist.
