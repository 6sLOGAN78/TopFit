---
phase: 05-grounded-agent-memory-mvp-launch
plan: "03"
subsystem: agent
tags: [grounding, sse, security, audit]
requires: ["05-00"]
provides:
  - "MarkerFilter: split-invariant [[job:ID]] streaming filter"
  - "GroundingAudit, audit_reply, decide, NEUTRAL_FALLBACK"
affects: [05-05, 05-07]
key-files:
  created:
    - backend/ranker/agent/grounding.py
    - backend/ranker/agent/audit.py
    - backend/tests/test_chat_grounding.py
decisions:
  - "Character-level state machine so output cannot depend on chunking"
  - "Pending buffer capped at 32 chars; overflowing [[ is dropped, other text kept"
metrics:
  tasks: 2
  completed: 2026-12-22
---

# Phase 5 Plan 03: Grounding filter and audit Summary

Split-invariant streaming filter that lets only tool-result job markers through, plus an audit that separates blocked attempts from delivered violations.

## What was built

- `MarkerFilter` (`feed`, `close`, `allow`) returns a `FilterResult` with text, emitted_ids, blocked_ids and stripped_links. Allowed markers pass verbatim. Fabricated markers are dropped and recorded. URLs, HTML tags and the URL part of markdown links are stripped, and the link text is kept. Unfinished markers are dropped at `close`.
- `audit_reply` produces a `GroundingAudit`. `decide` allows one repair and then strips. `NEUTRAL_FALLBACK` and `fallback_text` cover the case where every reference was blocked.

## Verification

- `uv run pytest -q tests/test_chat_grounding.py`: 7 passed (every two-way split and 1-char chunks give identical output).
- ruff and pyright on `ranker/agent`: clean.
- `agent/__init__.py` was not created (05-02 owns it). The namespace-package import works for tests.

## Deviations from Plan

None - plan executed as written. `MARKER_RE` is public so audit.py can import it without a pyright private-usage error.

## Unresolved

`make typecheck` was not run in full. Only pyright on `ranker/agent` was run, because the web typecheck is unrelated to this plan.

## Commits

- ad36be4 feat(05-03): incremental job-marker grounding filter
- dae2a93 feat(05-03): grounding delivery audit and repair policy

## Self-Check: PASSED
