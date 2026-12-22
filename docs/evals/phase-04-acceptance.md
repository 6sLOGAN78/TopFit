# Phase 4 release evidence

Local checks ran on 2026-12-22 using Python 3.14.2, uv 0.9.18, FastAPI 0.165.0, SQLAlchemy 2.1.9, PostgreSQL 18.7, pgvector 0.8.7, Node 22.23.4 and Next.js 16.4.6. The release uses the original feature weights and deterministic explanations. Live reranking is opt-in.

## Roadmap checks

1. Guest onboarding and review. [Profile API tests](../../backend/tests/test_profile_api.py) exercise real parsing with a fake model, explicit approval, anonymous access denial and deletion during upload. The [DOM suite](../../web/src/components/profile/onboarding.test.tsx) covers manual correction, nested fields and deletion confirmations. The upload notice discloses external processing. Migration 0013 prevents a delayed provider response from restoring deleted text.
2. Feed and Saved. The [feed tests](../../backend/tests/test_personal_feed.py) instrument the 100 candidates, 50 feature results and 20 scoring inputs. They test signed cursors, cross-owner access, changed profiles and stable positions after removal. [Card tests](../../web/src/components/feed/job-list.test.tsx) cover labels, feedback and closed jobs. A 390-pixel Chromium session exercised manual onboarding, saving, skipping with a reason, the saved list and keyboard-confirmed deletion against a local database.
3. Personalisation. [Feedback tests](../../backend/tests/test_feedback.py) and [ranking tests](../../backend/tests/test_profile_rank.py) verify typed penalties, preference priority, industry and company ordering, and diversity. Reviewed tags cover 968 of 1,692 frozen jobs. Unknown tags remain neutral.
4. Resilience. [Guest journey tests](../../backend/tests/test_guest_journey.py) exercise timeouts, malformed scores, 80% and 100% budget usage, repeat requests, feedback and erasure. The repeated scoring request makes no additional provider call. Phase 3 guest nDCG@10 remained 0.5780580004105417 with zero drop on the frozen snapshot.
5. Evaluation and privacy. Run `uv run ranker eval ablation --out /tmp/topfit-ablation` from backend against the loaded frozen database. The [seven-stage comparison](ablation.md) uses 243 blind AI ratings and zero human ratings. The owner accepted this comparison. Tuning reduced mean nDCG@10 from 0.4814 to 0.4695. Reranking reached 0.5295 and simulated feedback reached 0.5418, with wide overlapping intervals. Jev was skipped. [Erasure tests](../../backend/tests/test_erase_guest.py) cover the ownership inventory, rollback, late writes, unrelated accounts and anonymous cost preservation.

## Search load

One local API worker, FastEmbed with two threads and 46,000 synthetic jobs. Each 60-second k6 scenario scheduled 20 searches per second with rate limits disabled, an approved synthetic backend profile and eight repeated queries. Auto parsing was off. Checks required HTTP 200, a ranked item and no degraded flag.

| Mode | Valid searches | Dropped | Median | p95 | Target |
| --- | ---: | ---: | ---: | ---: | ---: |
| Feature ranking | 1,201 | 0 | 64.11 ms | 141.32 ms | 300 ms |
| Opt-in with fake scorer and real cache | 1,201 | 0 | 45.00 ms | 229.79 ms | 3 s |

An earlier feature run reached 3.18 s p95 with 40 missed iterations. Binary vector hydration, faster dot products and cached public title skills preceded the passing rerun. Both final runs include two setup requests in HTTP latency. The fake run recorded eight cold scoring calls at a simulated $0.000160 total and zero additional warm charges. Network cost was zero. These local results do not measure production capacity or uncached provider latency.

The [synthetic trial](rerank-bench.md) measured 4.39 s p95 for 20 jobs. The separate frozen evaluation used 20 attempts, 19 successful batches and $0.004339 recorded spend. Successful batches reached 3.263 s p95 and six exceeded the 2.8 s deadline. The live cold path misses the 3 s target. Production scoring stays off by default.

## Release checks

The web production build, lint, type checks, 58 web tests and OpenAPI freshness passed. The first full backend run exposed four stale test fixtures using nonexistent guest IDs. Creating genuine guest records fixed all seven reranker tests. The full backend rerun passed 1,303 tests with two deselected.

Production checklist for a disposable guest only

- Verify the configured HTTPS origin, secure cookie persistence after reload, CSRF rejection and CSP.
- Use a narrow viewport and keyboard navigation to save a synthetic profile and open the feed.
- Save one result, skip another with a reason and check Saved.
- Confirm deletion and check that the former session is invalid.

## Production check (2026-12-22)

This check ran against https://topfit.duckdns.org after main CI run 51034481189 passed every job, including deploy, for commit a649bf7. It used the app's built-in Chromium pane at a 375×812 mobile viewport with a mobile user agent. It was not a physical phone. It used one disposable guest with synthetic profile data, which was deleted at the end. Evidence is redacted: no cookie or token values are recorded.

| Check | Result |
|---|---|
| Security headers | CSP with a per-request nonce and `strict-dynamic`, HSTS `max-age=31536000`, and `strict-origin-when-cross-origin` referrer policy. There were no CSP or console errors during normal use. |
| Session cookie | The cookie is not readable from JavaScript (HttpOnly). The guest, profile and feed survived a full reload. |
| Origin and CSRF | Same-origin `POST /api/interactions` returned 403 with no token and 403 with a forged token. `POST /api/auth/guest` returned 403 from `https://evil.example` and with no Origin header, even with `X-Guest-Bootstrap: 1`. |
| Onboarding | "Continue without a resume" led to manual profile entry, with fields filled by keyboard (Tab between fields). The preferences step and "Save and view jobs" opened a ranked feed of Bengaluru backend roles with fit labels, reasons, missing skills, source and freshness. Before a profile existed, `GET /api/recommendations` returned 409 `profile_required`, and the UI showed "Create your profile" as designed. |
| Save | "Job saved." appeared, the job left the feed and stayed out after reload, and it appeared on the Saved page. |
| Skip | The reason sheet worked by keyboard alone: arrow keys chose "Wrong stack", Tab moved to "Skip job" and Enter confirmed. "Job skipped." appeared, focus moved to the next card, and the job stayed out after reload. |
| Deletion | Settings → "Delete all my data" requires typing DELETE. `DELETE /api/auth/account` returned 204 and the app went back to home. The former session then got 401 on `/api/profile` and `/api/saved`. |

Mouse clicks still opened the onboarding entry point, the settings sheet and the first Save. Text entry and the skip dialog used the keyboard.

Still open (not blocking this phase): live cold-path reranking misses the 3 s target, so it stays off by default. Feed cards list long "Missing skills" runs (40+ tags on some jobs), which is noisy on mobile.
