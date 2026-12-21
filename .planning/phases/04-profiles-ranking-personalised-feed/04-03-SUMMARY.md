---
phase: 04-profiles-ranking-personalised-feed
plan: "03"
subsystem: search
tags: [ranking, profiles, search]
provides: [Pure personalised ranking, reviewed company tag coverage]
affects: [feed, rerank, evaluation]
tech-stack:
  added: []
  patterns: [Pure scoring with supplied vectors and time]
key-files:
  created: [backend/ranker/services/company_tags.py, backend/config/company_tags.yaml, backend/tests/test_profile_rank.py]
  modified: [backend/ranker/search/rank.py, backend/ranker/search/config.py, backend/config/ranking.yaml]
key-decisions:
  - "Use normalized weighted scores directly on the unit interval for blending and fit thresholds."
  - "Keep unknown employer attributes neutral."
requirements-completed: [FND-08, RANK-01, RANK-02, RANK-06, RANK-07]
completed: 2026-12-22
---

# Phase 04 Plan 03 — Personalised ranking

The ranker filters skipped and feed-saved jobs before scoring 100 fused candidates. It keeps 50, blends supplied relevance for up to 20 and applies guest company deferral after sorting by score and ID. Results include weighted contributions, fit labels, evidence from the job and profile, and explicit skill gaps.

## Task commits

1. b76d068 implemented the ten normalized features and versioned defaults.
2. 5da5413 recorded reviewed employer evidence. 3926e75 completed ordering, explanations and the tag loader and report.

## Verification

- Both profile and guest suites passed with 29 tests via `uv run pytest -q tests/test_profile_rank.py tests/test_search_rank.py` in backend. Ruff and Pyright passed on the three Python files in the finishing commit.
- `uv run python -m ranker.services.company_tags` on the evaluation snapshot matched 17 employers covering 968 of 1,692 active canonical jobs. Industry was unknown for 42.79% and stage for 96.81%. The mapping is limited to employers with recorded evidence.
- Phase-wide make test and make typecheck are coordinated separately by the phase executor.

## Handoff

Call rank with diversify=False and no relevance for batch selection. The caller gates provider access and passes validated scores into the final ranking call. Join reviewed tags by normalized company key before ranking. MMR remains in Phase 6 per the roadmap. No changes to guest weights or retrieval mode.

## Self-Check: PASSED
