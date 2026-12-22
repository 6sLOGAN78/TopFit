---
phase: 03-hybrid-search-eval-baseline
audited: 2026-12-22
auditor: Claude (independent re-verification of Codex closure 9988eb6 / 296b8e7)
subject: 03-VERIFICATION.md (status passed, 17/17, 1 override)
status: confirmed_with_caveats
---

# Phase 3 audit

**Verdict: confirmed with caveats.** The code, tests and CI evidence support the 17/17 claim as the requirements are now worded. Nothing was fabricated. All the k6, CI and digest numbers I checked match their sources. The caveats are about how the claims are worded and where the evidence came from:

1. Two acceptance criteria (EVAL-02 and roadmap SC4) were rewritten in the same commit that closed the phase.
2. The latency claim is from a local workstation only.
3. The number used to justify the UI-06 override comes from an overloaded server and is out of date.
4. The new retrieval projection, the largest correctness-sensitive change, was never code-reviewed.

## Independent checks run

| Check | Result |
|---|---|
| `cd backend && uv run pytest -q` | **1303 passed, 2 deselected**, 154.9 s, exit 0 |
| `uv run ruff check .` / `ruff format --check .` | All checks passed / 238 files already formatted |
| `uv run python -m ranker.openapi_export --check` | exit 0 (not stale) |
| `web: npm test` | 8 files, 58 tests passed |
| `web: npm run typecheck` | passed |
| `gh secret list` | `EVAL_DATA_TOKEN` present (set 2026-12-21T11:50:44Z) |
| `gh run view 50796105287` | All jobs green. eval-gate log shows `"gate": "passed", "drop": 0.0`, then the control run `"gate": "failed", "drop": 0.03`. Snapshot checksum `OK`. |
| Latest main run 51034481189 (Phase 4 HEAD a649bf7) | eval-gate again `passed / drop 0.0` and control `failed / 0.03`. images and deploy ran. |
| `sha256sum evals/data/judgments.jsonl` | `017d0aef…a267`, matching `evals/baseline.json:39` |
| k6 JSON vs NOTES (local-retrieval) | k6_1: p95 45.979, 300 reqs, 0 failed. k6_20: p95 55.741, 6001 reqs, rate 20.001, 0 failed. Matches NOTES and VERIFICATION exactly. |

## Per-requirement verdicts

| ID | Verdict | Evidence / note |
|---|---|---|
| SRCH-02 | VERIFIED | `search/sql.py:28-37` (OR rewrite of plainto_tsquery, simple-config skills query). Lexical tests pass. |
| SRCH-03 | VERIFIED | Exact mode is `ranking.yaml:10`. `apply_vector_mode` is at `sql.py:271`. Full-K test in `test_search_retrieval.py:79` (`== 100`) plus `test_search_vector.py`. ADR 0004 records the benchmark. |
| SRCH-04 | VERIFIED | `_FUSE` (`sql.py:84`), `rrf_k: 60` |
| SRCH-05 | VERIFIED | Wired end to end: API params (`api/search.py:52-53`, with 1–90 validation), `SearchFilters` (`models.py:59-60`), SQL clauses `_EMPLOYMENT` and `_POSTED_WITHIN` (`sql.py:155-156`, unknown type kept, falls back to first_seen), rules parser (`parse.py:351,376`), projection mask (`retrieval.py:72-77`), openapi.json, web URL state (`search-params.ts:34-108`) and chips (`filter-chips.tsx:270-291`). Tests: `test_search_filters.py:133` (both legs), `test_search_retrieval.py:80-88`, `test_parse_rules.py`, `filters.test.ts`, `search-params.test.ts`. |
| SRCH-06 | VERIFIED, with caveats | The numbers are real but local-only. See section A. |
| SRCH-07 | VERIFIED | search_logs persistence, used by the parity test `test_search_retrieval.py:33-37` |
| EVAL-01 | VERIFIED | Snapshot digest checked in CI. CI also checks loaded rows == meta rows (1,692). |
| EVAL-02 | VERIFIED against the **amended** text only | No labels are mislabelled. See section C. |
| EVAL-03 | VERIFIED | `docs/evals/ranking.md` shows four metrics with bootstrap CIs. |
| EVAL-08 | VERIFIED | Confirmed live. See section D. |
| UI-01, UI-04, UI-05 | VERIFIED | Not re-examined in depth. Web tests and typecheck pass. No regressions seen. |
| UI-06 | PASSED (override). The decision is plausible but its stated rationale is unsound. | See section B. |
| OPS-03, OPS-10, SEC-04 | VERIFIED | OpenAPI check passes. CI has schemathesis, deploy-config and smoke. The latest run deployed. |

## A. SRCH-06 latency: real, but narrower than it reads

**What was measured** (`bench/local-retrieval/NOTES.md` and `k6_*.json`):

- **Hardware and data:** local workstation (i5-13500H). The API and DB were pinned to 2 cores (API 1 GiB, DB 1.5 GiB), with 1 uvicorn worker and FastEmbed on 2 threads. The data was 46,000 synthetic jobs: 2,000 real-embedded rows cloned 23× with jitter.
- **Load:** 5-minute constant-arrival-rate runs at 1 and 20 rps. Query embeddings were cold, because each query got a random suffix.
- **Warm state:** the projection was preloaded before readiness, and PostgreSQL buffers could be warm.
- **LLM:** a fake provider. 24 of 6,001 requests took the failed-fallback path.

**Calibration was reproduced.** The `local-before` run on the original SQL collapsed the same way the VM did: HTTP p95 22,847 ms at 20 rps, 4,357 dropped iterations (the VM showed 51.7 s and 71% failures). Local-to-VM SQL ratios are 0.45–0.98×, so the workstation is up to about 2× faster than the burstable B2ls_v2. The new p95 of 56 ms leaves plenty of headroom even after that factor, but CPU-credit throttling was never measured.

**Why it got fast.** `search/retrieval.py` and `search/postings.py` hold an **in-process numpy projection** of all active jobs: vectors, filter masks, and a re-implementation of `ts_rank_cd` for plain OR queries. The projection only *prunes* candidate IDs. SQL still re-applies every filter, re-scores both legs, fuses and hydrates (`sql.py:101-104`, `service.py:~420`). Rows whose postings can't be scored exactly are marked `uncertain` and always passed through to SQL (`postings.py:58-80`). The vector shortlist keeps a 0.001 boundary band.

**Result quality is preserved, on the evidence:**

- A differential test runs the search with the projection on and off and compares `ranked_ids`, `results`, `set_aside`, relax and page 2 (`tests/test_search_retrieval.py:20-88`). It covers C++, C#, .NET, Go, stop-word-only queries and the new filters.
- The frozen eval scores 0.6029956 with original labels on both implementations (NOTES "Ranking parity").
- CI runs with the projection on by default and reproduces a baseline computed with the pre-optimisation SQL, at drop 0.0.
- The 9988eb6 change to `ranking.yaml` was **comment-only** (line 10). Phase 4 later bumped `version` to 4 and added profile weights. Guest weights are unchanged, and the gate still shows drop 0.

**Caveats the VERIFICATION underplays:**

1. **Workstation only.** The VM, where the original failure was observed, has not been re-measured. ADR 0004:327 says so plainly. VERIFICATION SC3 states the p95 without the "local, synthetic" qualifier, and calls the runs "Cold HTTP results" even though the projection and buffers were warm. The roadmap does allow synthetic rows, so this is a wording overclaim, not a fake result.
2. **Writes fall back to the slow path.** Migration 0008 bumps the revision on *every* statement against `jobs`, so any ingest write invalidates the projection. Searches then fall back to the original SQL path, which at 46k rows was 22 s p95 under load, until the 15 s poll rebuilds it. API recreation to healthy took about 17 s, including the build. ADR 0004:321 admits that continuous writes can keep the API on the slow path, but latency during ingestion is unmeasured. At today's production size (about 3k jobs) the slow path is probably acceptable.
3. **Parse fallback is excluded.** SRCH-06 is measured only for searches with no model call. The bench query mix triggers the fallback 0.38% of the time, against 20.75% for the parse gold set and 30.8% for personas (`local-after/fallback_share.json`). Real cache misses carry the 3 s timeout. This is disclosed in `query-parse.md:91`, but it means "guest p95 < 300 ms" holds only for rule-parsed or cache-hit queries.
4. **Not code-reviewed.** `03-REVIEW.md` covers plans 15–20 only. `retrieval.py`, `postings.py` and migration 0008, about 500 lines of new correctness-sensitive code, appear nowhere in it (grep count 0).

## B. UI-06 override: the 45,500 ms figure is an overload artifact

`local-setaside/k6_u200.txt` shows avg 34.16 s, p95 45.55 s and max 60 s (the request timeout). 486 of 896 requests failed (54%), only 2.7 iterations/s completed against 20 offered, 5,090 iterations were dropped, and VUs were capped at 100. This is queueing under saturation, not the cost of one request. The "Conditional, 200" row in the same table (22,650 ms) is just the old `local-after/k6_exact_cold` run, so the whole set-aside HTTP comparison ran on the **pre-projection** code, where even the shipped conditional policy collapses.

The meaningful cost is the SQL: the count query alone is about 610–690 ms p95, and the full search is 750–1,200 ms p95. That still justifies "always-on misses 300 ms" **for the old code**. However:

- **Never re-measured after the redesign.** The current code prunes the set-aside universe through the projection (`service.py` `candidates(True)` and `build_set_aside_sql(..., pruned=True)`). Its cost has not been measured. `local-retrieval/NOTES.md` only gives a single EXPLAIN sample "before pruning" (632 ms). The override's premise may no longer hold, and always-on counts might now fit the budget.
- **Recommendation.** Reword the override reason to cite SQL p95 rather than "HTTP p95 45 s". Re-measure with `set_aside_when_results_below: 0` on the projection build before treating the override as permanent.
- **Checkbox mismatch.** REQUIREMENTS.md marks UI-06 `[x]`, while its traceability row says "Accepted override".

## C. EVAL-02: who produced which grades

| File | Grader | Pairs | Role |
|---|---|---|---|
| `evals/data/judgments.jsonl` `grade` | `anthropic/claude-haiku-5.5` | 243 | Original labels, unchanged |
| `judgments.jsonl` `ai_review` | `openai/codex` | 49 (seed-7 20% sample) | **Effective labels**. They override `grade` via `ranking_eval.py` `effective_grade`. |
| `judgments.jsonl` `human_grade` / `reviewed` | none | **0 / 0** | Not used for AI grades |
| `evals/data/codex_grader.jsonl` | `openai/codex` | 49 | Source of the ai_review values |
| `evals/data/second_grader.jsonl` | `anthropic/claude-opus-5-5` | 49 | Comparison only |
| `evals/data/ablation_grader.jsonl` (commit 3b1ba35, Phase 4) | Codex | 194 | **Separate file.** Does not touch judgments.jsonl or the Phase 3 baseline. |

**No mislabelling.** I verified that `human_grade` is null and `reviewed` is false on all 243 rows. AI grades live in a separate, typed `ai_review` field. `agreement_report(ai=False)` reports human pairs only, so it reports 0 (`grading.py:370-377`). Docs state it plainly: `ranking.md` says "Human review 0 of 243" and "No human agreement yet". VERIFICATION says "Human agreement remains unmeasured."

**Caveats:**

1. **The criteria changed with the closure.** The requirement and success-criterion text were rewritten in the closing commit 296b8e7. EVAL-02 went from "human review of every grade for a subset" to "independent blind AI review… (owner-approved)", and ROADMAP SC4 and CONTEXT D-14 changed the same way. Owner approval appears only as statements written by the same agent. There is no separate owner-authored record. Plan 03-22 still requires "The owner independently reviews all 49 sampled pairs" and "No human evidence means no changes to judgments or baseline", and was closed as superseded.
2. **The reviewer is the implementer.** The "independent" reviewer is Codex, the same agent that executed and closed the phase. It was blind to Haiku's grades, but it is not independent of the work.
3. **Agreement is weak.** Codex vs Haiku: 55.1% exact, quadratic κ 0.552, linear κ 0.406. Codex vs Opus, which I computed: 34/49 (69%) exact, 49/49 within one.
4. **The baseline went down.** Accepting the Codex labels moved 22 grades and **lowered the baseline** nDCG@10 from 0.603 to 0.578 (−0.0249). That is larger than the 0.02 gate tolerance, so the label change alone would have failed the old gate. It is documented as label-only, and parity across implementations was shown. Still, it is the "lower the gate" outcome that plan 03-22 forbade without human evidence.
5. **Not a gap, but notable.** On the accepted labels, plain `hybrid` (0.618) beats the shipped `hybrid_signals` (0.578), per `ranking.md`.

## D. EVAL-08: the CI gate runs and rejects a regression

`ci.yml:134-252`:

- The job checks the trusted ref, the snapshot and judgments digests against the baseline, `vector_mode == exact`, and that loaded rows == meta rows.
- The real gate asserts `gate == passed` and `drop <= 0.02`.
- The control writes a baseline 0.03 above the current score, requires exit 1, and asserts `gate == failed` and `drop == 0.03`.
- Main-branch images and deploy require `eval-gate.outputs.evaluated == 'true'` (`ci.yml:276`).

The logs for run 50796105287 and for the latest run 51034481189 both show the gate passing and the control failing as designed.

**Caveats:**

- The negative control tests the comparator by inflating the baseline. It does not inject a real ranking regression.
- PRs from untrusted forks skip the eval and the job still goes green. Same-repo owner PRs run it.

## E. Regressions from Phase 4

Tests, ruff, web tests and the eval gate all pass at HEAD, and guest ranking parity holds (drop 0). Two behaviour changes touch Phase 3 invariants:

1. **Projection and SQL disagree on salary for signed-in users.** `services/recommendations.py:57-61` floors `min_salary_inr_annual // 100000` into `filters.min_salary_lpa`, which the projection uses (`retrieval.py:73`). `service.py` then overrides the SQL bind `f_min_inr` with the exact annual value. The projection's eligible set becomes a superset, so its top `lex_k`/`vec_k` can include rows that SQL then drops. The result is fewer than K candidates per leg compared with pure SQL. The effect is a recall difference for personalised searches when the preferred salary is not a whole number of lakhs. Guests are unaffected. `test_exact_parity` does not cover this.
2. **Signed-in searches bypass the parse cache.** `parse.py` now skips the parse-fallback cache whenever `user_id` is set (privacy, Phase 4). For those users, "LLM parse only as a cached fallback" no longer holds: every fallback-triggering query makes a live call of up to 3 s. SRCH-06 is a guest requirement, so this is not a Phase 3 failure, but it should be tracked.

## Overclaims, mislabels, real gaps

**Overclaims (wording):**

- SC3 / "Receive results quickly" gives the p95 without "local workstation, synthetic, projection warm, no concurrent writes, VM pending". "Cold HTTP" refers only to query embeddings.
- The UI-06 override reason cites HTTP p95 of 45.5 s as a cost. It is a saturation and timeout artifact from pre-projection code.
- "Independent" AI review: the reviewer was the implementing agent.
- "17/17 under the revised criteria": the revisions to EVAL-02 and SC4 were made by the closing agent in the closing commit.

**Mislabels:** none found. AI grades are never stored as human grades, and the docs disclose that human agreement is unmeasured.

**Real gaps / follow-ups (none blocking under the current wording):**

1. Re-measure the set-aside cost on the projection build. UI-06 may now be fully achievable, which would make the override unnecessary.
2. Measure latency during ingestion writes, and the projection rebuild time and memory, on the production VM, with CPU-credit readings (ADR 0004:327).
3. Code-review `search/retrieval.py`, `search/postings.py` and migration 0008. They are absent from 03-REVIEW.
4. Fix the Phase 4 salary floor-vs-exact mismatch between the projection and SQL. Add a parity test with a non-lakh preference salary.
5. Get a real human calibration of a subset, if the portfolio is going to claim human-validated evaluation.
6. Record owner approval of the EVAL-02/SC4 amendment in an owner-authored artifact.

---
_Audited: 2026-12-22 · Not committed · 03-VERIFICATION.md left unchanged_
