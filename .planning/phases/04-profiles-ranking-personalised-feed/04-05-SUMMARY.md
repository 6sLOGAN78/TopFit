---
phase: 04-profiles-ranking-personalised-feed
plan: "05"
subsystem: api
tags: [profiles, embeddings, structured-output]
requires: [04-01, 04-02]
provides: [Profile draft extraction, approved profile edits, resume text deletion]
affects: [feedback, onboarding, ranking]
tech-stack:
  added: []
  patterns: [Guest ownership, row-locked partial updates]
key-files:
  created: [backend/migrations/versions/0010_profiles.py, backend/ranker/services/profile_models.py, backend/ranker/services/profiles.py, backend/ranker/api/profile.py, backend/tests/test_profile_api.py]
  modified: [backend/ranker/api/__init__.py, backend/ranker/llm/schemas.py, docs/openapi.json, web/src/lib/api]
requirements-completed: [PROF-01, PROF-02, PROF-03, PROF-04, PROF-06, FND-08]
duration: 6min
completed: 2026-12-22
---

# Phase 4 Plan 05 Summary

**Guest-owned profiles require explicit approval after extraction. Users can delete resume text while retaining approved fields.**

Migration 3312f6b adds user_profiles at 0010 since guest identities own 0009. Commit c715daf adds extraction, field edits, a generated multipart client, and integration tests. Preferences include disliked_companies for ranking. Use feedback_version alongside profile_hash for cache keys. First approval needs seniority. Null clears a section, while supplied arrays replace whole lists.

## Verification

The three profile tests and six OpenAPI contract tests passed against a disposable pgvector container and fake model. Six schema tests passed after excluding the empty base class from exported output schemas. Focused Ruff and Pyright checks passed. The coordinator owns integrated checks. No paid calls were made.

## Self-Check: PASSED
