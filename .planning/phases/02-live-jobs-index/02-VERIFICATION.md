---
phase: 02-live-jobs-index
verified: 2026-12-11T11:04:15Z
status: passed
resolved: 2026-12-11 (owner: "Fix both, then close")
score: 5/5 roadmap success criteria verified (SC2 relies on owner-measured production evidence in ADR 0001)
overrides_applied: 0
deferred:
  - truth: "Optional source expansion: Workable/Recruitee/Breezy/Personio boards (02-19), Workday tenants (02-20), Scrapling-based LinkedIn/Naukri/Indeed/Internshala retry (02-21)"
    addressed_in: "Phase 2 follow-up plans 02-19, 02-20, 02-21 (not executed)"
    evidence: "Owner added them 2026-11-28 after scope was met. No roadmap SC depends on them: SC2's 1500 target is met at 2927 (1664 without Arbeitnow)."
human_verification:
  - test: "Accept or fix Arbeitnow pacing before closing the phase. SC2 says the index is refreshed 'within source quotas'. ADR 0001 records 25 partial runs in 14 days from HTTP 429 during pagination."
    expected: "Owner decides that Arbeitnow 429s are a follow-up (index still above target without Arbeitnow, partial runs expire nothing), or asks for a pacing fix first (min_interval_seconds 1.0 -> ~3.0) and a recheck that runs end 'succeeded'."
    why_human: "This is a policy judgement on the wording 'within source quotas'. Arbeitnow has no published quota, and the 429s are rate-limit responses. The code behaves safely, but about 1263 of the 2927 active rows come from a source whose closed jobs only expire on the occasional complete run."
  - test: "Accept the worker memory risk or raise the limit. The worker sits at 995 MiB of its 1 GiB mem_limit at rest (peak 1026 MiB), with one unexplained restart on 2026-12-04."
    expected: "Owner raises worker mem_limit in deploy/compose.prod.yaml (e.g. 1.5-2g on the 4 GB host) or accepts it as a tracked follow-up."
    why_human: "Production-only behaviour. The code-side bound from 02-18 (per-board flush, 32-row embed pages) is present, but the at-rest number shows something else holds memory. A repeated OOM during the morning read would stop refreshes, although it would not wipe the index."
  - test: "Spot-check the 2026-12-11 production numbers in ADR 0001 over SSH (active canonical embedded count, last-24h ingest_runs, single scheduler_lock_acquired since the last restart)."
    expected: "Counts match the ADR: >= 1500 active canonical rows with embedding_model = 'BAAI/bge-small-en-v1.5', and morning-read runs finished before 01:00 UTC."
    why_human: "The verifier was told not to connect to production. SC2 is verified from the owner-recorded ADR measurement, not from an independent query."
---

# Phase 2: Live Jobs Index Verification Report

**Phase Goal:** Production holds a fresh, normalised, embedded index of real tech jobs from every source reachable without logins or anti-bot bypass (ADR 0001: Greenhouse/Lever/Ashby boards, Internshala listing pages, Remotive, Arbeitnow, RemoteOK, Jobicy; Adzuna ships disabled until a plan is active). A single worker refreshes it in a morning read on a schedule, and a refresh never wipes it. The shared LLM gateway and `tasks` queue are in place for every later phase.
**Verified:** 2026-12-11T11:04:15Z
**Status:** human_needed
**Re-verification:** No. Initial verification.

> **MVP-mode note:** ROADMAP marks Phase 2 `Mode: mvp`, but the goal is not a user story (`user-story.validate` returns `valid: false`). This is an infrastructure phase, so the standard goal-backward method was used and no User Flow Coverage table is included. To keep MVP mode on this phase, rewrite the goal as a user story with `/gsd mvp-phase 2`. Otherwise drop the `mvp` flag.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | ADR 0001 records per-source volume, quota and terms, the active-job target (1500), and the ING-13 pull-in decision | VERIFIED | `docs/decisions/0001-sources.md`: Measurements table (14 sources incl. blocked probes), Quota section (Adzuna "Pending activation: 25 test calls"), Terms per source, Volume math, `Active-job target: 1500`, `ING-13 decision: pull-in` with the D-14 rationale. |
| 2 | Production holds >= 1500 active tech jobs with a 384-d embedding and model name. One worker-process scheduler refreshes them in a morning read that finishes before 06:30 IST. Every run is in `ingest_runs` with counters. | VERIFIED (production half rests on ADR evidence; see human items) | **Code:** `jobs.embedding vector(384)` + `embedding_model` (migration 0004). `embed_missing` writes the model name (`embeddings/service.py:54`). Leader election uses `pg_try_advisory_lock(727274)` on a held connection (`worker/scheduler.py:42`). The API never imports APScheduler (`test_api_import_does_not_load_apscheduler`). `_validate_source` refuses to start unless each source has exactly one morning entry inside 21:30–00:00 UTC. `finish_run` writes fetched/inserted/updated/unchanged/expired/failed/skipped. **Prod (ADR, 2026-12-11):** 2927 active canonical embedded vs 1500 target, 0 canonical without embedding. Last morning-read run finished 23:30 UTC (limit 01:00 UTC). 2 runs per source in 24 h with D-20 counters. One scheduler leader. Caveats: Arbeitnow 429s (WARNING) and worker memory (WARNING). |
| 3 | Admin can trigger one source by CLI or endpoint. Re-runs are idempotent and unchanged jobs are not re-embedded. 429/5xx retry with backoff. A run under 50% of normal volume expires nothing. Adzuna and capped feeds expire by age, full feeds by missed complete runs. | VERIFIED | `ranker ingest <source>` (`cli.py:465`). `POST /api/admin/ingest/{source}` with HMAC token check, 202 and task enqueue (`api/admin.py`). Prod run 15:19 UTC re-ran remotive: inserted 0, unchanged 7. Upsert nulls the embedding only when `content_hash`/normalizer version changes (`store.py:103-104`), and `embed_missing` only touches `embedding IS NULL`. Tenacity retries 429/5xx/transport, 5 tries, `wait_random_exponential`, honours `Retry-After` capped at 120 s (`ingest/http.py`). `volume_guard` returns `below_50pct` / `cold_start` (`expiry.py`), and expiry runs only when `status == 'succeeded'` (`pipeline.py`). Adzuna/RemoteOK/Jobicy use `expiry_policy: ttl`; the rest use `absence` with `absence_missed_runs: 2` (`config/sources.yaml`). Tests: `test_insert_rerun_and_change`, `test_embed_on_insert_skip_unchanged_and_change`, `test_429_then_200`, `test_503_five_times_raises`, `test_e2e_volume_guard_blocks`, `test_e2e_partial_run_never_expires`, `test_expire_ttl`, `test_auth_and_enqueue`. |
| 4 | A sampled job shows a clean description, aliased city, remote_eligibility, INR salary with Adzuna estimate flag, seniority/employment/company, and correct C++/C#/Go/.NET/Node.js skills | VERIFIED | Spot-run in this session: `Bangalore, India` -> Bengaluru/IN, `Gurgaon` -> Gurugram, `NCR` -> Delhi/Gurugram/Noida. `USA Only` and "Remote (US only)" -> `us_only`. `₹12–18 LPA` -> 1.2M–1.8M INR/year. `$120k-150k per year` -> INR annual with fx date. "C++, C#, Go, .NET, Node.js" -> `cpp, csharp, dotnet, go, nodejs`, and "Let's go! We go fast." -> `[]`. HTML with `<script>` -> clean text. Taxonomy has 522 skills (>= 400). Adzuna maps `salary_is_predicted` -> `salary_is_estimate` (`sources/adzuna.py:148`). Search excludes `us_only` from India remote (`search/sql.py:101`). ADR prod sample: 5 rows with eligibility, INR salary, seniority, employment. Bengaluru 205 / Gurugram 34, with no raw alias spellings left. |
| 5 | Every LLM call goes through `ranker/llm/` with `llm_calls` logging, a budget check, typed outputs and a fake provider. `tasks` are claimed exactly once via SKIP LOCKED. | VERIFIED | `LLMGateway` is the only construction site (`llm/client.py:466`). No `anthropic`/`openai` imports outside `ranker/llm/`. Budget reservation runs under advisory lock 727275 against monthly `SUM(cost_usd)`. A schema guard rejects free-form dict/`{}` fields (`llm/schemas.py`). Fake provider in `llm/providers/fake.py`. Queue claim uses `FOR UPDATE SKIP LOCKED` (`tasks/queue.py:71`), tested by `test_two_consumers_process_each_task_exactly_once`. Prod: 6531 `enrich_job` tasks done, 2315 LLM calls logged, $0.50 this month. |

**Score:** 5/5 truths verified. SC2's production half rests on the owner-recorded ADR measurement.

### Deferred / not executed

| # | Item | Plan | Why it is not a gap |
|---|------|------|---------------------|
| 1 | Workable, Recruitee, Breezy, Personio board adapters | 02-19 | Optional expansion added 2026-11-28 after the scope was met. The goal names Greenhouse/Lever/Ashby only, and they are implemented. |
| 2 | Workday CXS tenants | 02-20 | Same as above. No SC depends on it. |
| 3 | Scrapling fetcher; LinkedIn/Naukri/Indeed adapters; Internshala retry | 02-21 | ADR 0001 lists these sites as blocked under D-15, and the goal's own qualifier ("without ... anti-bot bypass") excludes them. Optional under the owner's relaxed policy. |

These plans carry `gap_closure: true` in their frontmatter, but they do not close any gap against the roadmap SCs or the original Phase 2 requirements. They are future enhancements.

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `docs/decisions/0001-sources.md` | ING-00 ADR + production verdict | VERIFIED | 236 lines, `ING-12 status: met`. Recheck section is uncommitted in the working tree. |
| `backend/ranker/tasks/queue.py`, `consumer.py` | SKIP LOCKED queue | VERIFIED | Has backoff, deferral and a lease reaper. Wired through `worker/__main__.py` -> `consume_tasks`. |
| `backend/ranker/worker/scheduler.py`, `__main__.py` | Leader-locked scheduler | VERIFIED | Wired in `compose.prod.yaml` `worker` service (`python -m ranker.worker`). |
| `backend/ranker/llm/` | Gateway + providers | VERIFIED | Used by `ingest/enrich.py` (enrichment) and search parse/rerank. |
| `backend/ranker/ingest/pipeline.py`, `store.py`, `expiry.py`, `http.py` | Idempotent ingest, expiry, retry | VERIFIED | Called by CLI, task handler and admin enqueue path. |
| `backend/ranker/ingest/sources/*.py` | Remotive, Adzuna, Greenhouse, Lever, Ashby, Arbeitnow, RemoteOK, Jobicy, Internshala | VERIFIED | All registered. 7 of 8 enabled sources hold active prod rows. Internshala is blocked by a host challenge (see anti-patterns). |
| `backend/ranker/ingest/normalize/*`, `skills.py`, `config/skills.yaml` | Normalisers + taxonomy | VERIFIED | Behaviourally spot-checked above. |
| `backend/ranker/embeddings/` | fastembed embedder + backfill | VERIFIED | `ranker embed --missing/--all`. Shared embedder per worker. |
| `backend/ranker/api/admin.py` | Admin trigger | VERIFIED | Mounted under `/api/admin`. Returns 404 when the token is unset. |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|-----|--------|---------|
| scheduler cron | `tasks` | `_enqueue_ingest` with `dedupe_key=ingest:<src>` | WIRED | `register_source_jobs` |
| consumer | `run_ingest` | `make_ingest_handler` | WIRED | `tasks/handlers.py:51` |
| admin endpoint | `tasks` | `enqueue("ingest")` | WIRED | Prod admin-triggered run recorded at 15:19 UTC |
| `run_ingest` | embeddings | `embed_missing` after the fetch loop | WIRED | Embed failure downgrades the run to `partial` |
| `run_ingest` | expiry | `_expire` only on `succeeded` + volume guard | WIRED | |
| `run_ingest` | enrichment tasks -> LLMGateway | `enqueue_enrichment` | WIRED | 6531 done in prod |
| board adapters | per-board flush | `set_scope_flush` | WIRED | `boardbase.py:259` (02-18 memory bound) |

### Data-Flow Trace (Level 4)

| Artifact | Data | Source | Real data | Status |
|----------|------|--------|-----------|--------|
| `jobs` index | source postings | live public APIs via adapters | Yes. 2927 active canonical rows (ADR, 2026-12-11) | FLOWING |
| `jobs.embedding` | 384-d vectors | fastembed bge-small in worker | Yes. 0 canonical without embedding | FLOWING |
| `ingest_runs` | D-20 counters | `finish_run` | Yes. Per-source table in ADR | FLOWING |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Full backend suite (testcontainers PG18 + pgvector) | `cd backend && uv run pytest -q` | 1144 passed, 2 deselected (`llm` marker), 123.8 s | PASS |
| Lint | `uv run ruff check ranker tests` | All checks passed | PASS |
| CLI exposes ingest/embed/purge/expire-ttl/runs | `python -m ranker.cli --help` | All commands listed | PASS |
| Offline ingest eval | `ranker eval ingest --markdown` | in_scope 0.91 (n 70); matches ADR | PASS |
| Normaliser aliases / skills / salary / eligibility | ad-hoc script | Outputs listed under SC4 | PASS |

### Probe Execution

No `scripts/*/tests/probe-*.sh` exist and no probes are declared in the plans. Skipped.

### Requirements Coverage

| Requirement | Description (short) | Status | Evidence |
|-------------|---------------------|--------|----------|
| ING-00 | Measure sources, set target | SATISFIED | ADR 0001 |
| ING-01 | Remotive <= 4/day, terms | SATISFIED | `max_runs_per_day: 4` enforced in `run_ingest` (`RunQuotaReached`). 2 scheduled/day. |
| ING-02 | Adzuna within measured quota | SATISFIED (ships disabled) | Adapter with per-attempt call counting and quota. Measured budget is 0, so `enabled: false`, as the goal states. |
| ING-04 | SourceAdapter plugin | SATISFIED | `sources/base.py` + `register()` |
| ING-05 | Idempotent upsert | SATISFIED | `ON CONFLICT (source, source_job_id)` + hash. Test + prod rerun. |
| ING-06 | `ingest_runs` counters | SATISFIED | `store.finish_run` |
| ING-07 | Backoff + jitter, max 5 | SATISFIED | `ingest/http.py` |
| ING-08 | Per-source expiry + 50% guard | SATISFIED | `expiry.py` + tests. Prod partial runs expired 0. |
| ING-09 | Recompute only on hash change | SATISFIED | `store.py:103-104`, `test_pipeline_embed.py` |
| ING-11 | CLI + admin trigger | SATISFIED | `cli.py`, `api/admin.py` |
| ING-12 | Prod meets target | SATISFIED | 2927 >= 1500 (ADR, owner-measured) |
| ING-13 | Greenhouse/Lever/Ashby | SATISFIED | Board adapters + registry + discovery. 665/72/418 active in prod. |
| NORM-01 | Clean description | SATISFIED | `normalize/html.py` (nh3) |
| NORM-02 | Location + Indian aliases | SATISFIED | Spot-check + `config/cities.yaml` |
| NORM-03 | remote_eligibility | SATISFIED | `normalize/region.py` + search filter |
| NORM-04 | Salary -> INR annual, Adzuna estimates | SATISFIED | `normalize/salary.py`, `salary_is_estimate` |
| NORM-05 | Seniority/employment rules + LLM fallback | SATISFIED | `seniority.py`, `ingest/enrich.py` |
| NORM-06 | >= 400 skills, tricky tokens | SATISFIED | 522 skills. Spot-check passes. |
| NORM-07 | `companies` table | SATISFIED | Migration 0004, `store.upsert_companies` |
| SRCH-01 | bge-small 384-d + model name + backfill CLI | SATISFIED | `embeddings/`, `ranker embed` |
| FND-06 | LLM gateway | SATISFIED | `ranker/llm/` |
| FND-07 | `tasks` + SKIP LOCKED | SATISFIED | `tasks/queue.py` |
| OPS-02 | Scheduler in exactly one worker | SATISFIED | Advisory-lock leader. Not in API. |

No orphaned requirements: every Phase 2 ID in REQUIREMENTS.md appears in a plan. Bookkeeping lag: REQUIREMENTS.md traceability still shows most of these as "Pending", and ROADMAP shows `16/18 plans executed` with 02-15 and 02-18 unchecked, although both have SUMMARYs. The orchestrator should update these when it closes the phase.

### Anti-Patterns / Known Issues

| File / Area | Issue | Severity | Impact |
|-------------|-------|----------|--------|
| `config/sources.yaml` arbeitnow (`min_interval_seconds: 1.0`, `max_pages: 40`) | Prod: 25 of ~28 runs in 14 days ended `partial` on HTTP 429. Retry-After is already honoured by `ingest/http.py` (capped at 120 s), so the fix in the ADR has to be slower pacing, not Retry-After support. Partial runs correctly expire nothing. Stale Arbeitnow rows only leave on rare complete runs (1238 expired on 12-05). | WARNING | Hurts freshness for ~43% of active rows. Does not threaten ING-12 (1664 without Arbeitnow) and never wipes the index. |
| Internshala (prod host) | Bot-challenge page. `PoliteFetcher` stops by design (D-15). 28 failed runs, nothing written or expired. | WARNING (follow-up) | The goal names Internshala, but its qualifier "reachable without ... anti-bot bypass" excludes a challenged host. The adapter is implemented and tested. Not a blocker. |
| `deploy/compose.prod.yaml` worker `mem_limit: 1g` | 995 MiB at rest, peak 1026 MiB, one restart on 12-04 (cause not recorded). | WARNING | If OOM kills recur during the morning read, refreshes stop. `reap_abandoned_runs` marks them failed and nothing expires, so the index survives. |
| Debt markers (TBD/FIXME/XXX) in `ranker/`, `config/`, `migrations/` | None found | none | |

### Human Verification Required

### 1. Arbeitnow 429 and "within source quotas"

**Test:** Decide whether the recurring Arbeitnow 429s are acceptable for closing Phase 2, or fix pacing first (e.g. `min_interval_seconds: 3.0`) and confirm on prod that the next runs end `succeeded`.
**Expected:** An explicit owner decision, recorded in ADR 0001.
**Why human:** This is a judgement on the SC wording. The code behaves safely.

### 2. Worker memory headroom

**Test:** Raise worker `mem_limit`, or accept it as a tracked follow-up.
**Expected:** Headroom above the at-rest 995 MiB, or a written acceptance.
**Why human:** Production-only behaviour. The cause of the 12-04 exit is unknown.

### 3. Independent production spot-check

**Test:** Over SSH, re-query the active canonical embedded count, last-24h `ingest_runs`, and the scheduler lock events.
**Expected:** Matches ADR 0001 (2026-12-11).
**Why human:** The verifier was told not to access production.

### Gaps Summary

No blocking gaps. All five roadmap success criteria and all 23 Phase 2 requirements have implementing code, wiring and passing tests (1144 passed). Production evidence from 2026-12-11 shows the 1500 target exceeded at 2927 active canonical embedded jobs, still 1664 without Arbeitnow. The three known issues degrade operations but do not invalidate a criterion: refreshes never wipe the index, partial or failed runs expire nothing, and the count stays above target on fresh sources alone. Arbeitnow pacing is the issue closest to the SC2 wording, so it goes to the owner for a decision. Plans 02-19/20/21 are optional source expansion and are not gaps.

---

_Verified: 2026-12-11T11:04:15Z_
_Verifier: Claude (gsd-verifier)_

## Resolution (2026-12-11)

The owner chose "Fix both, then close":
- **Arbeitnow pacing:** `min_interval_seconds` raised from 1.0 to 3.0 in `backend/config/sources.yaml`. 40 pages now take about 2 min, and the morning read still ends well before 01:00 UTC. The next scheduled runs should end `succeeded`; check them in `ingest_runs`.
- **Worker memory:** `mem_limit` raised from 1g to 1536m in `deploy/compose.prod.yaml`. The host has 4 GB, and api plus db use about 0.6 GB at rest.
- **Production numbers:** the owner accepted the ADR 0001 recheck of 2026-12-11 as the production evidence for SC2.
- **Internshala:** remains a follow-up under plan 02-21.

Phase 2 is closed as **passed**. Plans 02-19, 02-20 and 02-21 are deferred.
