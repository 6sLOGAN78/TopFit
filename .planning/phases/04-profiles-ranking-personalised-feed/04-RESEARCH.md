---
phase: 04-profiles-ranking-personalised-feed
status: planning
---
# Phase 4 implementation research

## Decisions and evidence

Use the Phase 4 roadmap and REQUIREMENTS.md as scope. No separate context or AI spec was requested after the planning choices. SPEC.md §§8–14 supplies defaults. Preserve the deployed /api prefix and current JobResult wire types over the illustrative /api/v1 examples. Keep Phase 3 guest scoring intact. Phase 5 owns agent tools, chat and full profile management. Phase 6 owns accounts, Rocchio and MMR.

| Question | Finding and consequence |
|---|---|
| Can we reuse identity? | api/session.py signs a one-hour ping. search/ratelimit.py uses rk_gid for quotas. Neither authorizes reads. Introduce an independent revocable guest session and preserve both existing contracts. |
| What can leak between users? | migrations 0003 and 0006 already have nullable user_id. Bind searches, cursors and model calls to authenticated ownership. Do not equate historical guest identifiers with account IDs. Keep aggregate budget totals independent of deletion. |
| Where does scoring run? | search/rank.py already scores guest candidates and applies diversity. Extend it with pure inputs, a fixed clock and optional relevance, with orchestration in services/. Keep SQL, provider calls and embeddings outside rank. Reuse exact_config in evals/ranking_eval.py. |
| How to resolve OPEN-4? | Adopt the STATE.md default of a reviewed mapping for up to 300 frequent companies. Store evidence and date, normalize using the retrieval company key, report coverage and leave unknowns neutral. No inferred labels from company names. |
| What can we claim about speed? | Phase 3 parse latency does not measure rerank. No measured top-20 timeout is available. Collect cold and warm timings before enabling rerank. The six-second example cannot establish the three-second p95 target. Keep one scoring call. |
| How to grade? | Phase 3 verification flags Haiku judgments and incomplete human review. Recheck the final dataset. Require held-out human or different-family grades for comparisons, including Jev. Never silently substitute self-grades. |
| Is Jev ready? | llm/providers/jev.py exists for parsing. That alone does not confirm entitlement, price or pinned version for new tasks. Gate both optional classifiers and publish the reason when skipped. Keep explanations on Claude. |

## Handoff from Phase 3

Before execution read final 03-18 through 03-20 summaries, verification and ADR 0004. Capture actual vector mode, set-aside threshold, parse fallback share, search timing, eval snapshot and review counts. Reconcile changed paths and migration head. Preserve owner overrides. No live model calls, paid experiments or production changes during planning.

## Verification strategy

Use real Postgres via the backend test suite and fake providers for CI. Exercise two isolated guests, expired sessions, hostile uploads, retries, deletion during writes, provider failure and budget races. Use synthetic resumes. Run live benchmarks separately with explicit spending limits. Verify generated API parity, mobile and keyboard flows, plus a deployed cookie round trip. Keep evidence with plan summaries.
