---
phase: 06-better-results-launch-readiness
plan: "01"
subsystem: ingest
tags: [dedupe, expiry, enrichment, evals]
requires:
  - phase: 06-00
    provides: "Drift table"
provides:
  - "recompute_dedupe on TTL expiry, board drop and reactivation, in the same transaction"
  - "sweep_dedupe and the daily dedupe_sweep task (00:45 UTC)"
  - "ranker report-dedupe and docs/evals/dedupe.md"
affects: [06-02, 06-12]
tech-stack:
  added: []
  patterns: ["Status updates return dedupe keys and regroup through _change_and_regroup"]
key-files:
  created:
    - backend/ranker/evals/dedupe_report.py
    - backend/tests/test_dedupe_promotion.py
    - backend/tests/test_dedupe_report.py
    - docs/evals/dedupe.md
  modified:
    - backend/ranker/ingest/dedupe.py
    - backend/ranker/ingest/expiry.py
    - backend/ranker/ingest/enrich.py
    - backend/ranker/tasks/handlers.py
    - backend/ranker/worker/scheduler.py
    - backend/ranker/cli.py
    - backend/tests/test_scheduler_jobs.py
key-decisions:
  - "The key definition was not changed; four known false merges are strict xfails and need an owner decision"
  - "Merged pairs are counted as hidden row against shown row, not every pair in a group"
requirements-completed: []
completed: 2026-12-23
---

# Phase 6 Plan 01: Duplicate Job Removal Summary

**Expiry by any path now promotes the next duplicate, a daily sweep repairs stale keys, and a read-only report measures the grouping. Writing the fixture also exposed four kinds of false merge in the existing key.**

## Commits

| Task | Commits |
|---|---|
| 1. Promotion and current keys | 01350dc (tests), f2985c2 |
| 2. Daily sweep | 81437db (tests), 975ce0b |
| 3. Report | 674b48f |

## Tests that failed on the old code (Task 1)

- `test_ttl_sweep_promotes_the_duplicate`
- `test_ttl_unseen_rule_promotes_the_duplicate`
- `test_board_drop_promotes_and_reactivation_restores`
- `test_reactivation_restores_the_original_canonical`
- `test_enrichment_moves_the_row_to_its_new_group`
- `test_employer_listing_beats_a_newer_hn_comment`

The absence case passed on the old code, as the plan expected (regression test). For Task 2 the RED run was an import error (`sweep_dedupe` did not exist), so those tests were not seen failing one by one. Task 3's tests and code were written together, with no RED commit.

## Snapshot results

1,692 rows: 172 stale keys, all from enrichment changing seniority, 0 after one sweep, and no merges resulted. 28 near misses; read by an AI model from titles only, none looked like the same job. The snapshot holds only canonical rows, and its export removed near-identical embeddings, so it cannot measure merges and undercounts misses.

## Needs a decision: known false merges

The planned must-not-merge categories all pass. These different jobs merge today, before and after this plan:

1. **"Remote - US" and "Remote - India", same title.** The key holds only "remote". A newer US-only job can hide the India-eligible one.
2. Staff Engineer and Principal Engineer.
3. C++ Developer and C# Developer.
4. Software Engineer and Software Engineer IV.

Postings under a placeholder company name such as "Confidential" also merge with each other.
The fix is in `ingest/hashing.py` and `normalize/job.py`, outside this plan, and 06-RESEARCH section 3 settled the key. The daily sweep would rekey existing rows after a change, but it must compute the key from the same inputs.

## Deviations from Plan

- Task 3 used the snapshot instead of "snapshot unavailable", on the coordinator's instruction. The copy was checksum-verified, never committed, and deleted from this worktree afterwards.
- `boards.py` needed no change: `expire_dropped_board` regroups inside its caller's transaction.
- `tests/test_dedupe.py` was not changed: the HN ordering test is in `test_dedupe_promotion.py`.
- `tests/test_scheduler_jobs.py` gained an assertion for the 00:45 job.
- Rows without a company keep their key, because it cannot be rebuilt.

## Checks

- Full suite: 118 of 118 files, all 17 exit codes 0, 4 expected failures (the pairs above)
- `ruff check`, `ruff format --check`, `pyright`: clean
- `ranker report-dedupe --help` and the document heading check: pass

## Not proven

- Merge counts, flagged merges and near misses on production data (06-12).
- How often the known false merges happen in real data.
- Sweep duration and lock time on the production table.

## Self-Check: PASSED

## Follow-up by the orchestrator

The four known false merges are fixed, not left as expected failures. `hashing.py` now has `title_key` (level words get one spelling instead of being dropped; C++, C# and F# stay distinct) and `place_key` (a remote job carries its eligibility). Ingest, enrichment and the sweep all use them, and enrichment also rebuilds the key when eligibility changes. On the snapshot the near-miss count stays at 28. After deploy every row has a new key, so the first sweep rewrites most keys: until it runs, a duplicate re-ingested under a new key can show twice.
