---
phase: 04-profiles-ranking-personalised-feed
plan: "09"
subsystem: api
tags: [privacy, deletion, accounting]
requires: [04-01, 04-05, 04-06, 04-07]
provides: [Transactional account erasure]
affects: [settings, onboarding]
tech-stack:
  added: []
  patterns: [Schema inventory, advisory lock, cascading deletion]
key-files:
  created: [backend/ranker/services/erasure.py, backend/tests/test_erase_guest.py]
  modified: [backend/ranker/api/auth.py, backend/ranker/llm/client.py]
requirements-completed: [SEC-05, SEC-03, SEC-06]
duration: 4min
completed: 2026-12-22
---

# Phase 4 Plan 09 Summary

**DELETE /api/auth/account requires a session, same-origin CSRF token and JSON confirmation of DELETE.**

Commit 7ed9504 removes private data and expires both identity cookies. Anonymous monthly spend retains unsettled reservations at the reserved amount. Late settlements cannot recreate deleted rows. Guest rate counters are removed while independent IP throttles remain. The inventory tests flag new owner columns, JSON stores and foreign key paths.

## Verification

Sixteen deletion and model gateway tests passed on disposable pgvector, including a second guest, injected transaction failure, schema drift and delayed model settlement. Focused Ruff and Pyright checks passed.

## Deviations and handoff

Plan 04-06 already supplied migration 0011. API registration uses the existing auth router. The coordinator regenerates OpenAPI and the client with 04-08, and checks integrated cursor invalidation and the full suite.

## Self-Check: PASSED
