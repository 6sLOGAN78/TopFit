---
phase: 04-profiles-ranking-personalised-feed
plan: 13
status: complete
completed: 2026-12-22
---

# 04-13 Summary: guest journey regression, release evidence, production check

## What was done
- **Regression tests.** `backend/tests/test_guest_journey.py` covers the guest journey, warm scoring, degraded ranking (timeouts, malformed scores, budget at 80% and 100%) and erasure.
  - Repeated scoring requests make zero new provider calls.
  - The full backend suite passed 1,303 tests, with 2 deselected.
- **Release evidence.** `docs/evals/phase-04-acceptance.md` links each of the five roadmap criteria to measured results.
  - Local 20 rps search on 46k synthetic jobs had a p95 of 141 ms with feature ranking and 230 ms with the opt-in fake scorer and real cache.
- **CI and deploy.** Main run 51034481189 for commit a649bf7 passed every job, including schemathesis, eval-gate, images and deploy.
- **Production check (Task 2 checkpoint).** On 2026-12-22, one disposable guest on https://topfit.duckdns.org was checked at a 375×812 mobile viewport. Results:
  - **CSP and HSTS:** present.
  - **Session cookie:** HttpOnly and kept across reload.
  - **CSRF:** writes without a token or with a forged token got 403.
  - **Origin check:** foreign and missing origins got 403.
  - **Onboarding:** manual profile entry by keyboard opened the feed.
  - **Save and skip:** a saved job showed on the Saved page, and a skip with a reason worked by keyboard. Both jobs stayed out of the feed after reload.
  - **Deletion:** confirmed deletion returned 204, and the old session then got 401.
  - Redacted evidence is in the acceptance doc. 04-VERIFICATION is now `passed`.

## Deviations and limits
- **Mobile testing:** the mobile check used Chromium viewport emulation, not a physical phone.
- **Live reranking:** live cold reranking (3.263 s p95 on successful batches) misses the 3 s target. It stays opt-in and off by default.
- **Evaluation ratings:** the ablation uses blind AI ratings, accepted by the owner, and no human ratings. Jev stays unverified.
- **UX nit:** the "Missing skills" lists are long on some cards (40+ tags) and noisy on mobile.

## Handoff
Phase 4 is complete. Phase 5 (grounded agent, memory and MVP launch) is planned: docs(05) is at d6d0324.
