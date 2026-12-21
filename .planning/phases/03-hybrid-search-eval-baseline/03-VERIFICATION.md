---
phase: 03-hybrid-search-eval-baseline
verified: 2026-12-21T12:04:22Z
status: passed
score: 17/17 requirements verified (6/6 roadmap criteria including one override)
overrides_applied: 1
overrides:
  - truth: "UI-06 / SC1: results show 'set aside' counts per filter (demo query)"
    must_have: "UI-06 / SC1: results show set-aside counts per filter"
    accepted_at: "2026-12-20"
    status: accepted_tradeoff
    accepted_by: owner
    date: "2026-12-20"
    reason: "Compute set-aside counts only when fewer than 20 candidates are fused. Always-on HTTP p95 reached 45,553.57 ms for 200 jobs and 45,457.68 ms for 100 jobs against the 300 ms SRCH-06 target."
    evidence: ".planning/phases/03-hybrid-search-eval-baseline/bench/local-setaside/NOTES.md"
re_verification:
  previous_status: "gaps_found"
  previous_score: 15/17
  gaps_closed: ["EVAL-02 (owner-approved AI review)", "EVAL-08"]
  gaps_remaining: []
  regressions: []
gaps: []
---

# Phase 3 verification

**17 of 17 requirements pass under the revised Phase 3 criteria.** The owner accepted conditional counts on December 20 and replaced human grading with blind AI review on December 21. Human agreement remains unmeasured.

## User Flow Coverage

As a visitor, I want to type a natural-language query on the landing page, so that I quickly get relevant, filtered, fresh jobs with retrieval quality measured on a frozen eval set and protected by a CI gate.

| Step | Expected | Evidence | Status |
|---|---|---|---|
| Open the landing page and search as a guest | Jobs, sources, freshness and original links | `web/src/app/page.tsx`, `results-list.tsx` and `job-card.tsx` | VERIFIED |
| Edit job type and posting date | Updated results, URL, chips and relaxation options | `filter-chips.tsx`, `search-params.ts`, `api/search.py`, `search/sql.py` | VERIFIED |
| Understand exclusions | Counts appear for short lists only | The original demo returned 20 jobs with no counts. The owner approved this exception on 2026-12-20. | PASSED (override) |
| Receive results quickly | p95 under 300 ms | [Cold HTTP results](bench/local-retrieval/NOTES.md) pass at both loads. | VERIFIED |
| Rely on measured quality | Independent AI calibration and CI protection | 49 reviews, exact evaluation and a rejected 0.03 loss in [GitHub Actions](https://github.com/6sLOGAN78/TopFit/actions/runs/50796105287/job/156758264779). | VERIFIED |

## Roadmap success criteria

| Criterion | Status | Evidence |
|---|---|---|
| 1. Guest search, controls, counts, freshness and attribution | PASSED (override) | Below 20 fused candidates the service computes counts and relaxations. At 20 or more it skips them. The [owner decision](bench/local-setaside/NOTES.md) preserves this behavior. |
| 2. Skill disambiguation, sentences, full K and vector decision | VERIFIED | `test_search_lexical.py` covers C++, Go, C#, .NET, sentences and a legacy SQL oracle. `test_search_vector.py` checks K. ADR 0004 retains exact retrieval because city mean HNSW recall was 0.76 against 0.95 required. |
| 3. Speed, logging and guest limit | VERIFIED | p95 was 45.98 and 55.74 ms at 1 and 20 requests/s. All 6,301 requests were logged. Rate limiting is tested separately. |
| 4. Frozen evaluation and regression protection | VERIFIED | 12 scored personas, four metrics with bootstrap intervals and a non-skipped exact gate. The owner amended D-14 to accept AI review. |
| 5. Automatic migration and smoke checks | VERIFIED | `deploy/deploy.sh:34` upgrades before startup. CI calls `deploy/smoke.sh` for readyz and a nonempty software engineer search. |
| 6. Typed contract and checks | VERIFIED | CI checks the OpenAPI export, generated client diff and Schemathesis. `web/openapi-ts.config.ts` configures Zod and SDK generation. `backend/ranker/main.py` serves Scalar at /api/docs. |

## Requirements coverage

| ID | Plans | Status | Evidence |
|---|---|---|---|
| SRCH-02 | 01 | VERIFIED | `search/sql.py` resolves OR lexical and simple skills queries and binds both to the rank expression. |
| SRCH-03 | 01, 12 | VERIFIED | Independent vector limit and deterministic exact ordering, full-K regression tests and benchmark decision. |
| SRCH-04 | 01, 04 | VERIFIED | SQL fuses ranks with reciprocal weights and `ranking.yaml` sets k to 60. |
| SRCH-05 | 03, 15, 17 | VERIFIED | Active, eligibility, city, mode, seniority and salary clauses now include employment and recency in both retrieval legs. Unknown job types stay eligible. Dates fall back to first seen. |
| SRCH-06 | 03, 05, 11, 12, 14, 16, 18–21 | VERIFIED | [Exact local benchmark](bench/local-retrieval/NOTES.md) passed both cold runs. Real model misses remain separate. |
| SRCH-07 | 01, 04 | VERIFIED | `search/service.py` persists filters, feature scores, version, latency, degradation, fallback and parse duration. |
| EVAL-01 | 10, 13 | VERIFIED | `evals/snapshot.py` deduplicates and loads a frozen snapshot. Metadata records 1,692 rows and a SHA-256 digest. |
| EVAL-02 | 10, 13, 14, 22 | VERIFIED | The [review](../../../docs/evals/ranking.md) records 49 blind AI grades on 243 pooled pairs. Original grades remain present, with zero human reviews. |
| EVAL-03 | 09, 14 | VERIFIED | `evals/metrics.py` and `docs/evals/ranking.md` cover nDCG@10, Recall@50, MRR and P@5 with bootstrap intervals. |
| EVAL-08 | 09, 14, 23 | VERIFIED | The [live job](https://github.com/6sLOGAN78/TopFit/actions/runs/50796105287/job/156758264779) passed the real gate and rejected a synthetic 0.03 drop. |
| UI-01 | 06, 12 | VERIFIED | Search page mounts for guests and calls the generated client. |
| UI-04 | 01, 04, 06 | VERIFIED | Card uses the actual job URL, attribution, posting and freshness timestamps. |
| UI-05 | 03, 08 | VERIFIED | Chips edit explicit state. Empty results offer relaxations based on returned counts. |
| UI-06 | 03, 08, 20 | PASSED (override) | Always counting over 200 or 100 jobs raised loaded HTTP p95 to 45.55 or 45.46 s with more than 54% failures. Original full-page omission remains intentional. |
| OPS-03 | 07, 12 | VERIFIED | Deployment and smoke scripts wired to CI. |
| SEC-04 | 07 | VERIFIED | Postgres counters in `search/ratelimit.py`, guest limit 60/hour in settings and 429 envelope in `test_rate_limit.py`. |
| OPS-10 | 02 | VERIFIED | Export, typed client, reference and CI checks covered by criterion 6. |

## Artifact and data-flow checks

All 19 artifact declarations in plans 15–20 passed the SDK file checks. The SDK treated several filenames with appended function names as missing paths. Manual symbol tracing confirmed the links.

- `results-list.tsx:45–48` passes serialized URL state to the generated search client. `api/search.py:48–77` validates employment values and a 1–90 day window. Rules and explicit choices feed `compile_filters`, which binds `f_emp` and `f_since` before SQL limits. The response drives chips, job cards, set-aside counts and relaxations.
- `service.py:360–410` reuses resolved queries and passes the configured vector mode and set-aside settings to SQL. It records parse outcomes in the log. `bench/local.sh` loads synthetic rows, clones them and mounts local settings. The recorded row count matches both runs.
- The [review](03-REVIEW.md) records the resolved parser and Git portability issues. No unresolved debt markers surfaced in changed source. No shell probes or deferred human-check blocks were declared.

## Independent checks

- `python -m ranker.openapi_export --check` exited 0 from backend. Parsing “contract python last 7 days” returned contract and 7 days.
- The old SQL-only runs failed. Both [replacement runs](bench/local-retrieval/NOTES.md) exited 0, passed every k6 check and dropped no iterations. Frozen ranking scores matched the original twice.
- All six artifact declarations in plans 21–23 passed SDK checks. Three links needed manual tracing. The service calls `retrieval.checked` and `projection.shortlist` at lines 390 and 407. The baseline digest matches the actual judgments file. The [CI evidence](../../../docs/evals/ci-gate.md) links to the run and job for the workflow checked below.
- All 17 mapped requirements have source plans. No unresolved debt markers were found in changed application or workflow lines. No new human checks or shell probes were declared.

### Effective grades and CI

The owner's explicit change supersedes the human checkpoint in plan 03-22. I independently reproduced the ordered seed-7 sample from 243 unique pairs and matched all 49 scores to `codex_grader.jsonl`. The ranking evaluator uses `effective_grade` before calling the real search service. The priority is human, accepted AI, then original grade. The [measured report](../../../docs/evals/ranking.md) distinguishes the label change from retrieval behavior.

| Check | Observed result | Status |
|---|---|---|
| `uv run ranker eval agreement --ai` from backend | 49 comparisons, 55.1% exact and 98.0% within one. Quadratic κ 0.5524, linear κ 0.4059. | VERIFIED |
| `uv run ranker eval agreement` | Zero human reviews. Human agreement is undefined. | VERIFIED |
| [Run 50796105287](https://github.com/6sLOGAN78/TopFit/actions/runs/50796105287), push to main at `9988eb63eabd496e6f6295dd9c0b811cf1772b00` | Verified the trusted branch and commit, successful private snapshot fetch, checksum, migration and row-count-checked load. Application code, workflow and evaluation inputs match the tested revision. | VERIFIED |
| Real exact ranking | Job 156758264779 measured nDCG@10 of 0.5780580004105417 against an identical reference, drop 0. | VERIFIED |
| Synthetic loss | The same job recorded a failed gate against 0.6080580004105417. CI required exit 1 and a 0.03 drop, above the unchanged 0.02 limit. | VERIFIED |

The verification-only run excludes releases and deployment. This confirms the ranking checks on main. No production deployment, VM benchmark or new browser walkthrough was performed during this recheck.

The full main run succeeded. Backend CI passed 1,208 tests with two deselected. Web, Schemathesis, deployment configuration and the ranking gate all passed. GitHub skipped images, the release gate and production deployment.
