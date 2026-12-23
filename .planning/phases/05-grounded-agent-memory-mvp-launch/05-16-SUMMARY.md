---
phase: 05-grounded-agent-memory-mvp-launch
plan: "16"
subsystem: docs
status: "complete"
tags: [launch, readme, owner-review]
requires: ["05-12"]
provides:
  - "README.md: launch README with diagram, measured results and missed targets"
  - "backend/tests/test_readme_launch.py: README numbers must equal the reports"
requirements-completed: ["LNCH-01", "EVAL-06", "UI-12", "OPS-05"]
---

# Phase 5 Plan 16: Launch README and owner review

## Task 1: README

- Written after its tests, which failed first (6 of 8) and pass now.
- The Mermaid diagram was rendered in Chromium and read correctly.
- Full backend suite: 116 of 116 files, all exit 0. Ruff, format and pyright clean.

## Task 2: owner review (2026-12-23)

The owner was given six items: Sentry events carry no private data, the uptime monitor is green,
the chat journey on a phone, a memory made and deleted, dark mode, and the README. The reply,
verbatim:

> Approved

No item was reported as failed. The reply covers the list as a whole; no per-item evidence was
recorded, and the assistant did not see the owner's checks.

## Deviations

- The README says chat models are reached through OpenRouter, which is what production uses. The
  plan's diagram said Anthropic directly.
- It is titled TopFit, the public name, and mentions Ranker as the code name.

## Unresolved

- First token p95 is 4843 ms against a target of 2500 ms.
- The judge gave the job-details scenario 2 of 5 for faithfulness. Cause unknown.
