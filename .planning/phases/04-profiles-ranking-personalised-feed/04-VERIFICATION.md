---
phase: 04-profiles-ranking-personalised-feed
verified: 2026-12-22T10:30:23Z
status: passed
score: 5/5 roadmap criteria verified (production guest check 2026-12-22)
overrides_applied: 0
human_verification:
  - test: Check the public main CI and deployment, then complete the disposable mobile guest flow over HTTPS.
    expected: Guest persists across reload, writes require the allowed origin and CSRF token, CSP loads, feedback persists, deletion invalidates the session.
    why_human: Local browser and database tests cannot confirm the live reverse proxy, cookies or mobile keyboard flow.
---

# Phase 4 verification

## User Flow Coverage

As a visitor, I want to turn my resume into an editable profile and save or skip jobs, so that I get a ranked, explained feed that adapts to my choices and search keeps working when the LLM is down or over budget.

| Step | Expected | Code evidence | Status |
|---|---|---|---|
| Arrive and reload | Keep a private guest session on the deployed domain | web/src/lib/session.ts bootstraps the session. backend/ranker/api/auth.py issues an HTTP-only cookie and checks trusted origin and CSRF. web/src/proxy.ts creates per-request CSP nonces. | VERIFIED in production (2026-12-22) |
| Upload and review | Edit the draft, set preferences, discard the original file and optionally remove text | web/src/app/onboarding/page.tsx sends the upload and saves only on approval. backend/ranker/api/profile.py streams input to services/resume_files.py. services/profiles.py guards writes by upload generation. | VERIFIED locally |
| Browse and save | Explained cards, missing skills, eligibility, salary, source and saved jobs | web/src/app/feed and saved pages both render JobList. web/src/components/search/job-card.tsx shows evidence and suppresses closed links. | VERIFIED locally |
| Skip and revisit | Exclude acted-on jobs and change later ordering | services/interactions.py records owner-scoped state. services/preferences.py resolves skip reasons. services/recommendations.py filters IDs before scoring and passes penalties to search/rank.py. | VERIFIED locally |
| Search through a scoring failure | Still see ranked jobs and an availability notice | services/rerank.py catches provider, cache and budget failures. search/service.py propagates degradation. JobList renders DegradedNotice. | VERIFIED locally |
| Remove personal data | Delete only this guest and retain anonymous cost totals | settings-sheet.tsx requires DELETE. services/erasure.py locks the account and budget, transfers costs, removes tasks and logs, then cascades deletion. | VERIFIED locally |

## Roadmap criteria and requirements

All 23 requirement IDs assigned to this phase occur in the plans. No orphan requirements were found. Paths below use backend/ranker and backend/tests as roots.

| Criterion | Plans | Requirements | Evidence | Status |
|---|---|---|---|---|
| 1 Guest onboarding | 01, 02, 05, 11, 13 | SEC-01, PROF-01, PROF-02, PROF-03, PROF-04, PROF-06, UI-02 | test_guest_auth, test_resume_files, test_profile_api and onboarding.test cover isolation, file and page limits, subprocess timeout, one retry, nested edits, embedding updates and delayed deletion. | VERIFIED (local tests + production HTTPS check) |
| 2 Ranked and saved cards | 03, 07, 08, 12 | RANK-01, RANK-02, RANK-06, UI-03, UI-08 | test_personal_feed instruments 100→50→20. test_profile_rank covers company deferral and labels. test_feedback and job-list.test exercise paging, deduplication and closed jobs. | VERIFIED |
| 3 Feedback | 03, 07, 08, 12 | RANK-07, RANK-08 | test_feedback exercises all five reasons and explicit preference priority. test_profile_rank covers preferred and excluded industries, stage and disliked companies. Original positions survive removed results. | VERIFIED |
| 4 Resilience | 04, 06, 08, 13 | RANK-03, RANK-04, RANK-05, SEC-06 | llm/client.py checks committed and pending spend before dispatch. test_rerank exercises admission, job changes and concurrent reservations. test_guest_journey checks both routes at 80% and 100%, invalid scores, timeout and zero new warm calls. | VERIFIED |
| 5 Evaluation and privacy | 01, 05, 07–11, 13 | FND-08, RANK-11, EVAL-04, SEC-03, SEC-05 | evals/tune.py invokes production rank on persona-disjoint folds. evals/ablation.py checks the input digest and independent grades. test_erase_guest checks inventory, rollback, late writes and second-owner isolation. test_guest_auth covers the browser boundary. | VERIFIED locally |

## Required artifacts, links and data flow

The GSD artifact query found all 26 declared artifacts across 13 plans. The literal-path key-link check reported 13 unresolved references. Manual tracing resolved each through module imports, route calls, shared components or the evidence document.

| Plans | Verified connections |
|---|---|
| 01–04 | test_guest_auth imports require_user, test_resume_files imports resume_files, test_profile_rank calls rank and test_rerank_bench calls plan and run. |
| 05–08 | test_profile_api calls the upload and approval endpoints wired to profiles. test_rerank calls rerank. test_feedback imports record and load_feedback. test_personal_feed instruments recommendations.rank while exercising the feed and search. |
| 09–10 | test_erase_guest imports erasure and checks actual database rows. test_ablation exercises ablation and tune with changed inputs and separate folds. |
| 11–12 | onboarding.test renders the onboarding page. job-list.test renders the same JobList used by Feed and Saved. Generated API functions supply the profile draft and paginated items, backed by user_profiles, job_state, jobs and search_logs. Save and Skip invalidate the owner's list queries. |
| 13 | [Release evidence](../../../docs/evals/phase-04-acceptance.md) links directly to test_guest_journey.py and records its assertions. This link runs from documentation to the test. |

## Behavioral checks

- Independent offline run of `python -B -m pytest -p no:cacheprovider -q tests/test_profile_rank.py tests/test_ablation.py` passed 28 tests in 2.47 seconds.
- The [evaluation output](../../../docs/evals/ablation.json) contains 243 pairs and 12 folds. The replay file contains 19 score batches. The owner accepted blind Codex ratings, with no human grades. Jev remains unverified.
- The full local backend log recorded 1,303 passes and two deselections. No phase-specific shell probes or unresolved debt markers were found.
- Local search p95 was 141 ms with feature scoring and 230 ms with a fake scorer. Live successful batches took 3.263 seconds p95. The owner retained original weights and disabled live reranking by default. The cold live target remains unmet.

## Human verification required

**Done 2026-12-22.** Every step below passed on https://topfit.duckdns.org with a disposable guest. Redacted evidence is in docs/evals/phase-04-acceptance.md under "Production check (2026-12-22)". The mobile viewport was emulated in Chromium, not tested on a physical phone.


Check the main release workflow and deployed HTTPS page. In a disposable guest session, reload, confirm cookie continuity, check the security headers and rejected writes, then use a narrow viewport and keyboard to complete profile creation, Save, Skip, Saved and confirmed deletion. Verify the old session can no longer read the profile. Record redacted evidence before closing the phase.
