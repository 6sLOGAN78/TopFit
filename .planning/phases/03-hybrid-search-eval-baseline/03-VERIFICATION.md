---
phase: 03-hybrid-search-eval-baseline
verified: 2026-12-12T00:00:00Z
status: gaps_found
score: 12/17 requirements verified (3/6 roadmap success criteria fully met)
overrides_applied: 0
gaps:
  - truth: "SRCH-05: hard filters include employment type and posted-within-N-days, applied inside retrieval"
    status: failed
    reason: "SearchFilters and compile_filters support only geo, city, work_mode, seniority, min_salary and estimates. There is no employment_type or posted_within filter in the API, SQL, chips or UI. No CONTEXT/plan decision defers them."
    artifacts:
      - path: "backend/ranker/search/models.py"
        issue: "SearchFilters (lines 46-52) has no employment_type / posted_within_days; ChipField and SetAsideKey (lines 22-23) omit them"
      - path: "backend/ranker/search/sql.py"
        issue: "compile_filters (lines 139-161) and _CLAUSE_ORDER (lines 118-125) have no employment-type or posted-within clause"
      - path: "backend/ranker/api/search.py"
        issue: "GET /api/jobs/search (lines 39-51) takes no employment-type or posted-within query parameter"
    missing:
      - "employment_type filter (jobs.employment_type = ANY(...)), query param, chip, set-aside key"
      - "posted_within_days filter (coalesce(posted_at, first_seen_at) >= now() - interval), query param, chip, set-aside key"
      - "rules parser support (e.g. 'contract', 'internship', 'last 7 days'), tests, regenerated openapi.json + web client"
  - truth: "SRCH-06 / SC3: search p95 < 300 ms (no rerank) at production index size (synthetic rows allowed)"
    status: failed
    reason: "ADR 0004 measured p95 1.75-2.8 s per unloaded search at 45,950 rows and a k6 collapse at 20 rps (p95 51.7 s, 71% failed). The later conditional set-aside change has not been re-benchmarked; the ADR's own arithmetic puts the result at about 200-350 ms p95 and 5-8 rps. Both legs seq-scan; the HNSW and GIN indexes are never used. Also, the parse fallback timeout was raised to 3 s (commit 810a84e), so a cache-miss query that triggers the model fallback takes 1.2-2.8 s by design."
    artifacts:
      - path: "docs/decisions/0004-vector-search-mode.md"
        issue: "Decision 2: 'SRCH-06 at production-size data is not achieved; it remains an open gap'"
      - path: "backend/ranker/search/sql.py"
        issue: "_VEC_CTE ORDER BY dist, j.id (line 55) blocks HNSW ordering; lexical leg (lines 41-51) does not use GIN"
      - path: "backend/ranker/settings.py"
        issue: "parse_fallback_timeout_seconds = 3.0 (line 37) puts fallback searches above the SLO"
    missing:
      - "Remove the inner j.id tie-breaker (tie-break outside the LIMIT) and re-bench HNSW"
      - "GIN-driven lexical leg with LIMIT"
      - "Re-run S1 + k6 S3 (20 rps, 1 worker) at about 46k rows after the fixes, with CPU-credit readings, and record the numbers in ADR 0004"
      - "Decide how the parse fallback fits the SLO (async/background fill, lower timeout, or stating that the SLO excludes fallback misses)"
  - truth: "EVAL-02 / SC4: human review of every grade for a subset, agreement reported"
    status: failed
    reason: "Human-reviewed grades are 0 of 243 (evals/baseline.json judged_by_summary.human_reviewed = 0). The owner's blind pass was discarded (all 29 grades were 3). The 49-pair sample was graded by a second model (claude-opus-5-5) instead. The agreement numbers reproduce from the data (exact 75.5%, quadratic kappa 0.780, linear 0.683), but this is model-to-model agreement, not a human check. The tooling exists (ranker eval review --blind, ranker eval agreement)."
    artifacts:
      - path: "evals/baseline.json"
        issue: "human_reviewed: 0; second_grader block is a model (uncommitted change)"
      - path: "evals/data/second_grader.jsonl"
        issue: "49 model grades; untracked in git"
      - path: "docs/evals/ranking.md"
        issue: "'Human review: 0 of 243' (correctly disclosed; uncommitted edits)"
    missing:
      - "Owner runs `ranker eval review --blind --fraction 0.2 --seed 7` honestly, then `ranker eval agreement`; report human-vs-Haiku kappa in docs/evals/ranking.md and baseline.json"
      - "Commit second_grader.jsonl, the ranking.md and the baseline.json changes (keep the Opus check as a secondary row)"
  - truth: "EVAL-08 / SC4: CI fails a PR that drops nDCG@10 by more than 0.02"
    status: failed
    reason: "The eval-gate job and the gate logic exist and are tested, but the EVAL_DATA_TOKEN secret is absent (gh secret list shows only DEPLOY_* secrets; the EVAL_DATA_REPO variable is set). Every CI run skips the gate with a notice and reports success, so today no PR can fail on an nDCG regression. The 03-12 summary's 'eval-gate green' was this skip. No committed result file records a 'passed' gate run; the 8 files in evals/results/ are all gate=no_baseline variant runs."
    artifacts:
      - path: ".github/workflows/ci.yml"
        issue: "lines 155-164: skip=true when GH_TOKEN (secrets.EVAL_DATA_TOKEN) is empty"
    missing:
      - "Owner adds the EVAL_DATA_TOKEN Actions secret (read access to the private eval-data repo)"
      - "One CI run showing the gate step executed and passed; optionally a throwaway PR with a deliberately worse weight showing it fails"
  - truth: "UI-06 / SC1: results show 'set aside' counts per filter (demo query)"
    status: failed
    reason: "Intentional deviation (ADR 0004 decision 4-5): set-aside/relax counts are computed only when fewer than 20 candidates are fused (ranking.yaml set_aside_when_results_below: 20; service.py lines 394-411). The demo query 'backend python bengaluru 10 LPA remote ok' returned 20 items in prod, so it shows no set-aside counts. Empty and short lists still get set-aside and relax options. The root cause is the SRCH-06 latency gap; an override is reasonable if the owner accepts the trade-off."
    artifacts:
      - path: "backend/config/ranking.yaml"
        issue: "line 15: set_aside_when_results_below: 20"
      - path: "backend/ranker/search/service.py"
        issue: "line 395: set-aside query skipped when len(fused) >= 20"
    missing:
      - "Either a cheaper set-aside query so it can always run (counts over the fused pool, or an async second request), or an owner override accepting 'set-aside shown only for short lists'"
---

# Phase 3: Hybrid Search & Eval Baseline Verification Report

**Phase Goal:** Any visitor can type a natural-language query on the landing page and quickly get relevant, filtered, fresh jobs. Retrieval quality is measured on a frozen eval set and protected by a CI gate.
**Verified:** 2026-12-12
**Status:** gaps_found
**Re-verification:** No (initial verification)

The retrieval core is real, tested and deployed: OR lexical search, a skills tsvector, exact vector search with a full-K test, RRF, whitelisted filters, search_logs, rate limits, a typed contract, and the web UI with chips and cards. Three parts of the goal are not met:
- **"Quickly"** does not hold at the target index size.
- **Two filters** required by SRCH-05 are missing.
- **"Protected by a CI gate"** and the human-reviewed grades are not in place yet.

## Goal Achievement

### Roadmap Success Criteria

| # | Success criterion | Status | Evidence |
|---|---|---|---|
| 1 | Guest searches the demo query on the landing page and sees chips, set-aside counts, relax options, attribution, freshness and a link | PARTIAL (FAILED on set-aside) | Landing page renders the search page (`web/src/app/page.tsx:10-13`). Chips, parse summary, set-aside line and relax suggestions are wired (`web/src/components/search/results-list.tsx:98-149`). The card shows `via {source_display_name} · posted Xd ago · checked Yh ago` and a link (`job-card.tsx:208-216`). Owner UAT in prod: "UAT ok" (03-12 summary). **But** set-aside counts are skipped when 20 or more candidates are fused (`service.py:394-395`), so the demo query (20 items in prod) shows none. |
| 2 | Retrieval correct: C++/C#/Go/.NET, full sentences, vector full K, ADR with benchmark | VERIFIED | Tests `test_search_lexical.py:34-73` (cpp vs c decoy, go, nodejs, csharp/dotnet, full sentence OR-joined), `test_search_vector.py:45-65` (exact and HNSW return full K; default ef_search would truncate). `docs/decisions/0004-vector-search-mode.md` has the S1 matrix and the exact decision. |
| 3 | p95 < 300 ms at production size; search_logs; 429 over 60/h | FAILED (latency) | ADR 0004: p95 1753-2799 ms at 45,950 rows; k6 at 20 rps collapsed. The post-change numbers are not measured. search_logs and the 429 parts are verified (see SRCH-07, SEC-04). |
| 4 | One-command eval on a frozen deduplicated snapshot, 10-15 personas, human-reviewed grades with agreement, 4 metrics with CIs, and a CI gate that fails on a drop > 0.02 | FAILED (human review and CI gate) | Eval command, metrics and CIs verified. Human-reviewed grades: 0. CI gate skips with no secret. |
| 5 | Deploy runs Alembic automatically, then readyz + one-search smoke | VERIFIED | `deploy/deploy.sh:33-34` (`alembic upgrade head` before api up), `deploy/smoke.sh:25-30` (readyz + `/api/jobs/search?q=software engineer`, items > 0), invoked from `ci.yml:345-347`. |
| 6 | Typed contract: openapi.json staleness, Zod + typed client, Scalar, Schemathesis | VERIFIED | `ci.yml:44` (`openapi_export --check`), `ci.yml:69` (gen:api + `git diff --exit-code`), `web/openapi-ts.config.ts:8-10` (zod + sdk validator + TanStack Query), `backend/ranker/main.py:69-72` (Scalar at /api/docs), `ci.yml:126-127` (Schemathesis with not_a_server_error and response_schema_conformance). |

**Score:** 3/6 success criteria fully met; 12/17 requirements verified.

### Requirements Coverage

| Requirement | Status | Evidence |
|---|---|---|
| SRCH-02 OR lexical + simple-config skills vector | SATISFIED | `sql.py:28-37` (plainto_tsquery with ' & ' rewritten to ' \| ', simple-config skills tsquery), `sql.py:41-51`; migration `migrations/versions/0006_search.py`; tests `test_search_lexical.py:34-73` |
| SRCH-03 Vector returns full K; benchmark-chosen mode; legs query jobs directly | SATISFIED | `sql.py:53-60` (no shared base CTE), `sql.py:212-220` (exact vs hnsw with ef_search 200 + iterative scan), `ranking.yaml:10` `vector_mode: exact`, ADR 0004 (EXPLAIN matrix), `test_search_vector.py:45-65` |
| SRCH-04 RRF k=60 | SATISFIED | `sql.py:64-70` (`sum(1.0/(rrf_k + r))`), `ranking.yaml:9` `rrf_k: 60`, `test_search_rrf.py` |
| SRCH-05 Hard filters incl. employment type and posted within N days | **BLOCKED (partial)** | Active, geo/remote eligibility, city, work mode, seniority, min salary (unknown kept and penalised) exist (`sql.py:93-161`). **employment_type and posted-within are absent** from `models.py:46-52`, `sql.py:139-161` and `api/search.py:39-51`. |
| SRCH-06 p95 < 300 ms at production size; rules-first parsing, cached LLM fallback | **BLOCKED** | Rules first and a cached, time-boxed fallback: `parse.py:471-489, 529-595`. Latency: ADR 0004 measured 1.7-2.8 s p95 at 46k rows, not re-measured after the set-aside change; the fallback timeout is now 3 s (`settings.py:37`). |
| SRCH-07 search_logs with query, filters, per-feature scores, pipeline version, latency, degraded | SATISFIED | `service.py:478-512` (filters, parse, results with `features`, pv, latency_ms, degraded); `0006_search.py`; tests `test_search_logs.py:13-45` |
| EVAL-01 Deduplicated frozen snapshot with embeddings, private, loads into eval DB | SATISFIED | `ranker/evals/snapshot.py:97, 133-179` (canonical + dedupe_key + cos > 0.97 near-dup drop), `evals/data/snapshot.meta.json` (1692 rows, sha256), hash-checked load in `ci.yml:166` and `test_eval_snapshot.py` |
| EVAL-02 10-15 personas, graded 0-3, human review of a subset, agreement reported | **BLOCKED (partial)** | 13 personas (12 with judgments), 243 pairs graded 0-3 by Haiku (`evals/data/judgments.jsonl`). Human-reviewed = 0 (`evals/baseline.json`). The agreement reported is Opus vs Haiku (reproduced: n=49, exact 0.755, kappa_q 0.780, kappa_lin 0.683). That is not a human check. |
| EVAL-03 nDCG@10, Recall@50, MRR, P@5 with bootstrap CIs | SATISFIED | `ranker/evals/metrics.py:15-75` (metrics, seeded percentile bootstrap); `docs/evals/ranking.md` tables with 95% CIs; `test_eval_metrics.py` |
| EVAL-08 CI runs no-LLM exact eval and fails on a drop > 0.02 | **BLOCKED (operational)** | Logic: `ranking_eval.py:251-260`, `cli.py:588`, `test_eval_gate.py:54, 213`; job `ci.yml:130-196`. **The EVAL_DATA_TOKEN secret is missing, so the gate always skips.** |
| UI-01 Guest search from the landing page without sign-up | SATISFIED | `web/src/app/page.tsx`, `search-page.tsx`; prod UAT in the 03-12 summary |
| UI-04 Freshness line + link to the original | SATISFIED | `job-card.tsx:208-216`, `web/src/lib/format.ts:12-33` |
| UI-05 Editable chips; relax options on empty results | SATISFIED | `filter-chips.tsx`, `relax-suggestions.tsx`, `results-list.tsx:99-199`; empty results have fused < 20, so set-aside and relax run |
| UI-06 Set-aside counts | **BLOCKED (intentional deviation)** | Shown only when fused < 20 (`ranking.yaml:15`, `service.py:395`); a full page returns `set_aside: []`. Override candidate. |
| OPS-03 Auto migrations + readyz + one-search smoke | SATISFIED | `deploy/deploy.sh:33-34`, `deploy/smoke.sh:25-30`, `ci.yml:345-347` |
| SEC-04 Postgres-counter rate limits, 429 in the standard shape (search part; chat limits belong to Phase 5) | SATISFIED | `ratelimit.py:27-32` (INSERT ... ON CONFLICT ... RETURNING), `ratelimit.py:86-118`, `settings.py:39` (60/h), `errors.py:27-32`; `test_rate_limit.py:36` (429 + envelope) |
| OPS-10 Typed contract end to end | SATISFIED | See SC6 |

No orphaned requirements: all 17 IDs mapped to Phase 3 in REQUIREMENTS.md are claimed by plans.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|---|---|---|---|
| Full backend suite (testcontainers PG18 + pgvector, no network/LLM) | `cd backend && uv run pytest -q` | 1144 passed, 2 deselected, 121.6 s | PASS |
| Agreement numbers reproduce from the data files | recompute weighted_kappa over judgments.jsonl x second_grader.jsonl | n=49, exact 0.755, kappa_q 0.780, kappa_lin 0.683 | PASS (they match the docs) |
| Eval gate secret present | `gh secret list` | No EVAL_DATA_TOKEN; EVAL_DATA_REPO variable set | FAIL |
| Recent CI on main | `gh run list` | success, but with eval-gate skipped | INFO |
| Eval gate on the real snapshot | not runnable here (private snapshot not on disk) | — | SKIP |

### Probe Execution

Step 7c: SKIPPED. The phase declares no `probe-*.sh` scripts.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|---|---|---|---|---|
| (search, api, evals, web search components) | — | TBD/FIXME/XXX/TODO | none found | — |
| `backend/ranker/settings.py` | 37 | 3 s parse fallback on the hot path | Warning | Fallback-triggering cache misses add 1.2-2.8 s to a search (query-parse.md: Haiku p95 2.8 s) |
| `evals/data/second_grader.jsonl`, `docs/evals/ranking.md`, `evals/baseline.json` | — | Uncommitted / untracked | Info | The agreement evidence is not in git yet; the orchestrator should commit it |
| `evals/results/` | — | No stored 'passed' gate run | Info | The "two local gate runs passed" claim in the 03-14 summary has no committed artifact |
| `docs/evals/query-parse.md` | — | Gold set not owner-reviewed | Info | D-17 numbers rest on draft labels (disclosed) |

### Human Verification Required

None beyond the gaps. Owner UAT of the deployed UI was recorded in 03-12. The human-review item is tracked as the EVAL-02 gap.

### Gaps Summary

Five gaps, from three root causes:

1. **Latency at scale (SRCH-06, and UI-06 as a side effect).** At about 46k rows each search seq-scans both legs and costs about 1 s of CPU. To stay near the SLO, the set-aside query was made conditional, so a full results page no longer shows set-aside counts. Latency was not re-measured after that change. The 3 s parse-fallback timeout adds another path that goes over the SLO. The fixes are the follow-ups in ADR 0004 (HNSW ordering without the inner tie-breaker, a GIN-driven lexical leg), then a new k6 run. If those make set-aside cheap, UI-06 can go back to always-on; otherwise the owner can override UI-06.
2. **Missing filters (SRCH-05).** The employment-type and posted-within-N-days filters were never planned or built. This is a contract change touching models, SQL, the parser, chips, openapi.json and the web client.
3. **Eval trust and enforcement (EVAL-02, EVAL-08).**
   - All grades come from one LLM judge, cross-checked only by a second LLM. No human-reviewed subset exists.
   - The CI gate is inert until the owner adds `EVAL_DATA_TOKEN`.
   - Both are owner actions and need no code: an honest blind review pass, and adding the secret.

Phase 6's "LLM judge calibrated against ≥ 50 human labels" is a related but separate v1 criterion. It does not cover the MVP EVAL-02 requirement, so this gap is not deferred.

---

_Verified: 2026-12-12_
_Verifier: Claude (gsd-verifier)_
