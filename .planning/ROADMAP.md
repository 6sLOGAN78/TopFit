# Roadmap: Ranker

## Overview

Ranker is built as a vertical MVP first, then completed to full v1. Phases 1–5 deliver every `[MVP]` requirement (the SPEC.md §18 ship-and-apply cut line, about 10–12 days) so the owner can apply to Elip with a live, deployed product. Phase 6 adds the remaining v1 work.

The order follows the research:

- Deploy a walking skeleton on the real domain on day 1.
- Run the source-viability spike before writing ingestion code.
- Build the LLM gateway and `tasks` queue once, early.
- Prove retrieval correctness and the eval harness before ranking.
- Build the `services/` layer and pure `rank()` before the agent.
- Start frontend work in parallel from the search phase onward.

SPEC.md §17 used phases 0–10. This roadmap compresses them into 6 coarse phases:

| This roadmap | SPEC/research phases |
|---|---|
| 1 | 0 |
| 2 | 1–2 |
| 3 | 3 + 7a |
| 4 | 4–5 + parts of 8 |
| 5 | 6, 7b, MVP parts of 8–10 |
| 6 | post-MVP v1: results and launch readiness |
| 7 | post-MVP v1: accounts, chat extras, memory |
| 8 | post-MVP v1: public evals, observability, launch proof |

## Milestones

- **MVP (ship-and-apply):** Phases 1–5. All 88 `[MVP]` requirements, plus FND-07 (`tasks` queue). FND-07 is pulled forward on purpose because MVP memory extraction (MEM-02) depends on it.
- **v1 complete:** Phases 6–8. The remaining 25 non-MVP v1 requirements (split from one phase on 2026-12-22).

## Phases

**Phase Numbering:**

- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Decimal phases appear between their surrounding integers in numeric order.

- [x] **Phase 1: Foundations & Walking-Skeleton Deploy** - Pinned monorepo, CI, and a live API + pgvector on the production custom domain from day 1 (completed 2026-11-21)
- [x] **Phase 2: Live Jobs Index** - Source spike, then scheduled, idempotent, normalised, embedded ingestion from the free source mix (Greenhouse/Lever/Ashby boards, Internshala, Remotive, Arbeitnow, RemoteOK, Jobicy; Adzuna adapter ready but disabled), plus the LLM gateway and tasks queue (completed 2026-12-11)
- [x] **Phase 3: Hybrid Search & Eval Baseline** - Correct lexical + vector + RRF retrieval with hard filters, guest search UI with chips, and a frozen-snapshot eval with a CI gate (completed 2026-12-21)
- [x] **Phase 4: Profiles, Ranking & Personalised Feed** - Resume → editable profile, services/ + pure rank(), cached LLM rerank with degraded mode, fit labels, save/skip, ablation, guest-session security (completed 2026-12-22)
- [x] **Phase 5: Grounded Agent, Memory & MVP Launch** - Streaming tool-calling chat with grounding and cross-session memory, profile page, accessibility polish, Sentry, README: MVP is live
- [x] **Phase 6: Better Results & Launch Readiness** - HN jobs, dedupe gaps, Rocchio/MMR, pagination, job detail, about/privacy, impressions, backups, retention, load test, dependency audits
- [ ] **Phase 7: Accounts, Chat Extras & Memory** - Email + password accounts that keep guest data, profile through chat, compare jobs, superseding memories
- [ ] **Phase 8: Public Evals, Observability & Launch Proof** - Calibrated judge, resume eval, /evals page, admin dashboard, Prometheus/Grafana, demo video, real users

## Phase Details

### Phase 1: Foundations & Walking-Skeleton Deploy

**Goal**: A pinned, CI-checked monorepo runs locally with one command, and a walking skeleton (API with the embedding model loaded + Postgres/pgvector) is live over HTTPS on the production custom domain
**Mode:** mvp
**Depends on**: Nothing (first phase)
**Requirements**: FND-01, FND-02, FND-03, FND-04, FND-05, OPS-01, OPS-04, SEC-07
**Success Criteria** (what must be TRUE):

  1. A developer runs `make dev` and gets db (`pgvector/pgvector` PG18, pgvector ≥ 0.8.3), api, worker and web running locally, with toolchain versions pinned as in FND-02 (Python 3.14, SQLAlchemy 2.1, TypeScript ~5.9.3, APScheduler < 4).
  2. `https://api.ranker.<tld>/readyz` on the production host reports DB reachable, pgvector version asserted ≥ 0.8.3, and the embedding model loaded from the image with no network download at startup. `/healthz` responds, and api memory (RSS) is measured and recorded.
  3. The Next.js shell on `ranker.<tld>` completes a cookie round-trip with `api.ranker.<tld>` (same registrable domain, HTTPS).
  4. Every pull request shows passing ruff, pyright, pytest (testcontainers on the same pgvector image) and Docker build checks in GitHub Actions.
  5. API logs are JSON with request IDs. A test proves resume text, message content and email fields never appear in logs, and `.env.example` documents every secret.

**Plans:** 7/7 plans complete

Plans:
**Wave 1**

- [x] 01-01-PLAN.md — Backend API slice: pinned uv package, /api/healthz, /api/readyz (pgvector extversion + 384-d probe), signed cookie ping, baseline migration, stub worker (wave 1)
- [x] 01-05-PLAN.md — Production deploy artifacts: Caddyfile (single origin), compose.prod.yaml, bootstrap/deploy/smoke/measure-memory scripts (wave 1)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 01-02-PLAN.md — Web status page: pinned Next.js 16 + shadcn shell running health and cookie round-trip checks against the real API (wave 2)
- [x] 01-03-PLAN.md — SEC-07 logging: structlog JSON, request IDs, PII redaction proven on rendered output (wave 2)

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 01-04-PLAN.md — Images with baked offline model, `make dev` Compose stack, Makefile, documented .env.example, pre-commit, README (wave 3)

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 01-06-PLAN.md — GitHub Actions: CI gates, offline image smoke, GHCR publish, secrets-gated SSH deploy + HTTPS smoke (wave 4)

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 01-07-PLAN.md — Batched owner checkpoint (Student Pack, VM, DNS, repo, secrets), first deploy, memory/cold-start ADR, browser check (wave 5)

**Research**: Not needed (standard patterns). Confirm the VPS plan's RAM before provisioning.

### Phase 2: Live Jobs Index

**Goal**: Production holds a fresh, normalised, embedded index of real tech jobs from every source reachable without logins or anti-bot bypass (ADR 0001: Greenhouse/Lever/Ashby boards, Internshala listing pages, Remotive, Arbeitnow, RemoteOK, Jobicy; Adzuna ships disabled until a plan is active). A single worker refreshes it in a morning read on a schedule, and a refresh never wipes it. The shared LLM gateway and `tasks` queue are in place for every later phase.
**Mode:** mvp
**Depends on**: Phase 1
**Requirements**: ING-00, ING-01, ING-02, ING-04, ING-05, ING-06, ING-07, ING-08, ING-09, ING-11, ING-12, ING-13 (pulled in per ADR 0001 / D-14), NORM-01, NORM-02, NORM-03, NORM-04, NORM-05, NORM-06, NORM-07, SRCH-01, FND-06, FND-07, OPS-02
**Success Criteria** (what must be TRUE):

  1. `docs/decisions/0001-sources.md` records the measured per-source volume, quota and terms, plus the resulting active-job target. It records the decision to pull Greenhouse/Lever/Ashby (ING-13) into this phase and the target of 1500 active jobs from free sources.
  2. The production index holds the ING-00 target (1500) of active tech jobs, each with a 384-d embedding and its model name. A scheduler running in exactly one worker process keeps it refreshed within source quotas in a morning read that finishes before 06:30 IST, and every run appears in `ingest_runs` with fetched/inserted/updated/unchanged/expired/failed counts.
  3. An admin can trigger one source with `ranker ingest <source>` or the admin endpoint:
     - Re-running the same batch leaves the database unchanged, and unchanged jobs are not re-embedded.
     - 429/5xx responses are retried with backoff.
     - A run that fetches under 50% of its normal volume expires nothing.
     - Adzuna and capped-window feeds expire by age; full-feed sources expire by missed complete runs.
  4. A sampled job shows:
     - a clean description
     - city/country/remote type with Indian aliases resolved (Bangalore → Bengaluru, Gurgaon → Gurugram)
     - `remote_eligibility`, so US-only remote is not a match for India users
     - INR-annual salary, with Adzuna predictions flagged as estimates
     - seniority, employment type and a normalised company
     - taxonomy skills, with C++, C#, Go, .NET and Node.js extracted correctly
  5. Every LLM call goes through `ranker/llm/`:
     - logged to `llm_calls`
     - budget-checked
     - typed outputs
     - runnable against the fake provider in tests

     Background jobs enqueued in `tasks` are picked up by the worker exactly once, using `SKIP LOCKED`.
**Plans:** 18/21 plans complete

Plans:
**Wave 1**

- [x] 02-01-PLAN.md — ING-00 spike CLI, owner sitting (Adzuna keys, quota, terms, package check), dependency batch, ADR 0001 with target and ING-13 decision
- [x] 02-02-PLAN.md — Typed YAML config loader, Postgres `tasks` queue (SKIP LOCKED), worker consumer and leader-locked scheduler (FND-07, OPS-02)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 02-03-PLAN.md — LLM gateway: fake + Anthropic providers, llm_calls logging, $5 monthly budget, typed schemas, content-block pass-through (FND-06)
- [x] 02-04-PLAN.md — Location (+ on-site days, D-19), remote-eligibility and tech/geo scope rules + ADR 0002 (NORM-02, NORM-03)
- [x] 02-05-PLAN.md — Salary/FX, seniority/employment, company normalisers and D-19 dealbreaker rules (visa, relocation, industry, stage, size) + ADR 0003 (NORM-04, NORM-05, NORM-07)
- [x] 02-06-PLAN.md — ≥ 400-skill taxonomy + matcher and description cleaner (NORM-06, NORM-01)

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 02-07-PLAN.md — Remotive slice part 1: jobs-index migration (with D-18/D-19/D-20 columns), SourceAdapter contract, retrying HTTP with honest UA and per-attempt counting, Remotive adapter (ING-01, ING-04, ING-07)

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 02-08-PLAN.md — Remotive slice part 2: normalize_job (incl. dealbreaker fields), hashing, idempotent upsert, ingest_runs lifecycle with in_scope counter, `ranker ingest` (ING-05, ING-06, ING-11)

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 02-09-PLAN.md — Embeddings in every run + `ranker embed` backfill, change-only re-embed (SRCH-01, ING-09)
- [x] 02-10-PLAN.md — Adzuna adapter within the measured quota (every retry counted), auto-backfill, key redaction; ships disabled while the budget is 0 (ING-02)
- [x] 02-12-PLAN.md — LLM fallback enrichment tasks with cache, no-key deferral and a 7-day outage deferral cap (NORM-03/05, D-08, D-11)

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 02-11-PLAN.md — Expiry (absence/TTL) with 50% volume guard, cross-source duplicate grouping, repost/ghost signals with run counters, `purge-source` (ING-08, D-18)

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 02-13-PLAN.md — Scheduled sources in the leader worker with the D-17 morning-read window, ingest/TTL handlers, admin trigger endpoint, config self-check, memory limits (OPS-02, ING-11)

**Wave 8** *(blocked on Wave 7 completion)*

- [x] 02-14-PLAN.md — Greenhouse, Lever and Ashby boards with India-heavy seeds from the spike, seed sync on every fetch and guarded discovery (ING-13)

**Wave 9** *(blocked on Wave 8 completion)*

- [x] 02-16-PLAN.md — Arbeitnow, RemoteOK, Jobicy API adapters and the D-15 Internshala listing-page adapter with a polite robots-aware fetcher (D-14, D-15)

**Wave 10** *(blocked on Wave 9 completion)*

- [x] 02-17-PLAN.md — Ingestion evals: ~100 labelled real postings, `ranker eval ingest` with a CI floor, `ranker runs report` (D-20)

**Wave 11** *(blocked on Wave 10 completion)*

- [x] 02-15-PLAN.md — Production secrets, one-off-container backfill of all free sources, morning-read check, eval label review and ING-12 verdict against 1500 in ADR 0001 (owner checkpoints)

**Wave 12** *(gap closure; blocked on 02-14 and 02-16)*

- [x] 02-18-PLAN.md — Gap closure: board-drop expiry with guarded age fallback, one-board-at-a-time ingest memory bound (Greenhouse OOM risk), cheap readyz + hidden SQL params (CR-01/WR-04), Lever/Ashby display names, Jobicy geo validation, ECB FX refresh (ING-08, ING-13, NORM-04, OPS-02, OPS-04, SEC-07)

**Research**: Yes. Run `/gsd:plan-phase --research-phase 2`: live Adzuna quota, `results_per_page`/`max_days_old`/`sort_by`, ToS on storing descriptions; Greenhouse/Lever board APIs as a fallback volume source.

### Phase 3: Hybrid Search & Eval Baseline

**Goal**: As a visitor, I want to type a natural-language query on the landing page, so that I quickly get relevant, filtered, fresh jobs with retrieval quality measured on a frozen eval set and protected by a CI gate.
**Mode:** mvp
**Depends on**: Phase 2
**Requirements**: SRCH-02, SRCH-03, SRCH-04, SRCH-05, SRCH-06, SRCH-07, EVAL-01, EVAL-02, EVAL-03, EVAL-08, UI-01, UI-04, UI-05, UI-06, OPS-03, SEC-04, OPS-10
**Success Criteria** (what must be TRUE):

  1. A guest types "backend python bengaluru 10 LPA remote ok" on the landing page without signing up and sees:
     - results with editable filter chips showing how the query was parsed
     - "set aside" counts per filter
     - "relax filter" options when nothing matches
     - on every card: source attribution, the "posted Xd ago · checked Yh ago" line and a link to the original posting
  2. Retrieval is correct:
     - Queries containing C++, C#, Go or .NET match the right jobs.
     - Full-sentence queries return lexical hits rather than collapsing to zero.
     - A test asserts the vector leg returns the full requested K.
     - The exact-vs-HNSW choice is recorded in an ADR with benchmark numbers.
  3. Search p95 is under 300 ms at production index size (synthetic rows allowed if the real index is smaller). Every search is logged to `search_logs` with filters, per-feature scores, pipeline version and latency. A guest over 60 searches/hour gets a 429 in the standard error shape.
  4. One command runs the ranking eval on the frozen, deduplicated snapshot over 10–15 personas (owner-approved blind AI review, agreement reported) and reports nDCG@10, Recall@50, MRR and P@5 with bootstrap CIs. CI fails a PR that drops nDCG@10 by more than 0.02.
  5. Every production deploy runs Alembic migrations automatically, then a `/readyz` + one-search smoke test.
  6. The API contract is typed end to end: `docs/openapi.json` is regenerated from the Pydantic models and a stale copy fails CI; the web app uses Zod schemas and a typed query client generated from it, so a breaking API change fails the web build; `/api/docs` shows a Scalar API reference; Schemathesis runs against every endpoint and finds no 5xx or schema-mismatched responses.

**Plans**: 23/23 plans complete (7 original waves, 4 completed gap waves, and one follow-up wave)

Plans:
**Wave 1**

- [x] 03-01-PLAN.md — Hybrid retrieval API slice: skills_tsv + search_logs migration, OR lexical + exact vector + RRF, /api/jobs/search and /api/meta with the full contract

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 03-02-PLAN.md — API contract pipeline: package legitimacy checkpoint, error envelope, Scalar, OpenAPI export + staleness, hey-api client, Schemathesis CI
- [x] 03-03-PLAN.md — Rules query parser, whitelisted hard filters (D-08 geography, D-09 salary), set-aside and relax counts

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 03-04-PLAN.md — Guest ranking signals, company cap, why-matched line, signed Load-more cursor, eval SearchOptions
- [x] 03-05-PLAN.md — Jev access checkpoint (S4), per-request gateway providers, JevProvider, cached/time-boxed model fallback, ADR 0006
- [x] 03-06-PLAN.md — Web search page: TopFit hero, URL state, job cards, Load more, degraded/429/error states

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 03-07-PLAN.md — Postgres rate limits (SEC-04), retention prune, one-search deploy smoke (OPS-03)
- [x] 03-08-PLAN.md — Web chips, parse summary, set-aside line, relax suggestions, parse-model settings sheet
- [x] 03-09-PLAN.md — Eval metrics + bootstrap CIs + weighted kappa, `ranker eval ranking` gate, CI eval-gate job

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 03-10-PLAN.md — Snapshot export/load, candidate pooling, LLM grading, blind review and agreement tooling
- [x] 03-12-PLAN.md — Production deploy + owner UAT, spikes S1/S3 on the VM, ADR 0004 (exact vs HNSW)

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 03-11-PLAN.md — D-17 query-parse eval harness and 50-query gold set
- [x] 03-13-PLAN.md — Eval dataset: private snapshot repo + token, personas, snapshot, pooling and grading

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 03-14-PLAN.md — Owner blind review, weight tuning (ADR 0005), baseline + armed CI gate, live D-17 run

**Gap closure (from 03-VERIFICATION.md)**

*Gap Wave 1*

- [x] 03-15-PLAN.md — SRCH-05 backend: employment-type and posted-within filters (contract, SQL, API, rules parser, chips, openapi.json)
- [x] 03-16-PLAN.md — SRCH-06: local CPU-pinned 46k-row synthetic bench (bench_synth, recall, k6) and pre-fix baseline

*Gap Wave 2*

- [x] 03-17-PLAN.md — SRCH-05 web: regenerated client, Job type / Posted within chips, set-aside and relax wording
- [x] 03-18-PLAN.md — SRCH-06: HNSW-orderable vector leg, constant-tsquery GIN lexical leg, parse-fallback outcome logging and share tool

*Gap Wave 3*

- [x] 03-19-PLAN.md — SRCH-06: post-fix re-measure (S1, recall, k6 20 rps), vector_mode by rule, ADR 0004 + query-parse.md honest update

*Gap Wave 4*

- [x] 03-20-PLAN.md — UI-06: measure always-on set-aside cost, owner decision, apply config or record override

**Follow-up wave 1** (03-21 through 03-23 start together)

- [x] 03-21-PLAN.md — SRCH-06 exact retrieval optimization, freshness, ranking parity and cold HTTP measurements
- [x] 03-22-PLAN.md — EVAL-02 seeded blind AI review and agreement (owner-approved)
- [x] 03-23-PLAN.md — EVAL-08 CI regression control and proof on the combined revision after 03-21 and 03-22

**UI hint**: yes
**Research**: Yes. Run `/gsd:plan-phase --research-phase 3`. This research is empirical: exact vs HNSW benchmark at ~50k rows, tsvector tokenisation check, k6 at 20 rps with 1 uvicorn worker. Plan explicit spike tasks.

### Phase 4: Profiles, Ranking & Personalised Feed

**Goal**: As a visitor, I want to turn my resume into an editable profile and save or skip jobs, so that I get a ranked, explained feed that adapts to my choices and search keeps working when the LLM is down or over budget.
**Mode:** mvp
**Depends on**: Phase 3
**Requirements**: SEC-01, SEC-03, SEC-05, SEC-06, PROF-01, PROF-02, PROF-03, PROF-04, PROF-06, FND-08, RANK-01, RANK-02, RANK-03, RANK-04, RANK-05, RANK-06, RANK-07, RANK-08, RANK-11, EVAL-04, UI-02, UI-03, UI-08
**Success Criteria** (what must be TRUE):

  1. Onboarding with a guest session:
     - A first-time visitor gets a guest session (signed httpOnly cookie, works in production).
     - They upload a PDF, DOCX or TXT resume, review and edit every extracted profile field, and set preferences.
     - Oversized, scanned or invalid files get a clear error.
     - The original file is never stored, and the extracted text can be deleted.
  2. The feed shows ranked cards with:
     - a Strong / Good / Stretch fit label (no percentages), reasons and missing skills
     - salary, location and remote eligibility, and source attribution
     - Save, Skip-with-reason and Open

     No single company floods the list, and the saved-jobs page lists everything the user saved.

  3. Personalisation:
     - Skipping a job as "too senior" or "wrong location" visibly changes the next feed.
     - Saved and skipped jobs do not reappear in the feed.
     - Disliked companies and excluded industries are pushed down.
  4. When the LLM fails, times out or is over budget, search and feed still return feature-ranked results flagged `degraded` with rule-based reasons and never a 5xx. At 80% of the monthly budget, guests lose rerank. Repeating an identical query reuses the rerank cache.
  5. One command produces the ablation table (lexical → vector → hybrid → features → tuned → + rerank → + personalisation) by calling the production `rank()` with different configs, with weights tuned under persona cross-validation. Delete-my-data leaves zero rows in every user-linked table. State-changing requests are CSRF-protected, with security headers and CORS restricted to the web origin.

**Plans**: 13 plans in 8 waves. Execution depends on Phase 3 verification.

[Research](phases/04-profiles-ranking-personalised-feed/04-RESEARCH.md) · [UI contract](phases/04-profiles-ranking-personalised-feed/04-UI-SPEC.md)


**Wave 1** *(after Phase 3)*

- [x] [04-01](phases/04-profiles-ranking-personalised-feed/04-01-PLAN.md) — Establish revocable guest sessions and browser protections
- [x] [04-02](phases/04-profiles-ranking-personalised-feed/04-02-PLAN.md) — Extract bounded text from untrusted resumes
- [x] [04-03](phases/04-profiles-ranking-personalised-feed/04-03-PLAN.md) — Implement deterministic personalised feature scoring
- [x] [04-04](phases/04-profiles-ranking-personalised-feed/04-04-PLAN.md) — Measure the Haiku scoring envelope

**Wave 2** *(after Wave 1)*

- [x] [04-05](phases/04-profiles-ranking-personalised-feed/04-05-PLAN.md) — Review and persist profiles with deletable resume text
- [x] [04-06](phases/04-profiles-ranking-personalised-feed/04-06-PLAN.md) — Enforce budget and cache structured reranking

**Wave 3** *(after Wave 2)*

- [x] [04-07](phases/04-profiles-ranking-personalised-feed/04-07-PLAN.md) — Persist feedback and update structured preferences

**Wave 4** *(after Wave 3)*

- [x] [04-08](phases/04-profiles-ranking-personalised-feed/04-08-PLAN.md) — Serve ranked search and recommendations

**Wave 5** *(after Wave 4)*

- [x] [04-09](phases/04-profiles-ranking-personalised-feed/04-09-PLAN.md) — Erase all guest data without resetting spend
- [x] [04-10](phases/04-profiles-ranking-personalised-feed/04-10-PLAN.md) — Tune weights and publish independent ablations

**Wave 6** *(after Wave 5)*

- [x] [04-11](phases/04-profiles-ranking-personalised-feed/04-11-PLAN.md) — Build editable onboarding and privacy controls

**Wave 7** *(after Wave 6)*

- [x] [04-12](phases/04-profiles-ranking-personalised-feed/04-12-PLAN.md) — Connect personalised cards, skip feedback and saved jobs

**Wave 8** *(after Wave 7)*

- [ ] [04-13](phases/04-profiles-ranking-personalised-feed/04-13-PLAN.md) — Verify the complete guest journey and release evidence

**Cross-cutting constraints**

Keep guest search available during model outages. Use session ownership on all private data. Preserve Phase 3 benchmark decisions. Keep generated API contracts synchronized and use the production rank function in evaluations.

**UI hint**: yes
**Research**: Yes. Run `/gsd:plan-phase --research-phase 4`: measure Haiku rerank latency/throughput with structured outputs (grammar compile cost, chunk sizing) before fixing the timeout. Decide on company industry/stage data (OPEN-4).
**Owner note (2026-11-22), Jev:** add Jev (TypeSafe AI's multiple-choice "decision model") as an optional `ranker/llm/` provider for the dealbreaker set-aside (yes/no + confidence) and the Strong/Good/Stretch fit label. Add an ablation row comparing Jev and Claude Haiku on fit-label accuracy, latency and cost. Jev can't write reasons or chat, so Claude stays for those. Gate: confirmed API access, pricing/free tier and a pinned version (e.g. `jev-1.13.0`). See `.planning/phases/03-hybrid-search-eval-baseline/03-CONTEXT.md` D-06/D-07/D-17 (Phase 3 adds the provider for query parsing).

### Phase 5: Grounded Agent, Memory & MVP Launch

**Goal**: Users can chat with a grounded agent that finds and explains real jobs and remembers their preferences across sessions. The MVP is publicly launched with monitoring and a README.
**Mode:** mvp
**Depends on**: Phase 4
**Requirements**: AGENT-01, AGENT-02, AGENT-03, AGENT-04, AGENT-05, AGENT-06, AGENT-08, AGENT-09, MEM-01, MEM-02, MEM-03, MEM-05, MEM-06, EVAL-06, UI-07, UI-09, UI-12, UI-13, OPS-05, LNCH-01
**Success Criteria** (what must be TRUE):

  1. A user types "backend roles in Bengaluru, Python, at least ₹10 LPA, remote is fine" on the chat page and sees:
     - streaming tokens, tool status and job cards side by side (stacked on mobile), streaming unbuffered through the production proxy
     - stated preferences applied and briefly confirmed
     - at most one clarifying question, asked only when role or location is unknown
  2. Every job the agent mentions comes from its tool results. The scenario eval (10 scenarios, including prompt injection hidden in job text) shows zero ungrounded job references, 100% injection resistance, and a reported faithfulness score.
  3. A preference stated in one conversation (e.g. "no early-stage startups") changes results in a later conversation. The user can see that memory on the profile page, along with editable preferences and delete-all-data. Deleting the memory reverts its effect on preferences.
  4. When the LLM is down or the monthly budget is exhausted, chat shows a clear message and offers plain search instead of failing.
  5. Launch readiness:
     - Every page works at 360 px with no horizontal scroll, is keyboard-accessible, meets AA contrast and supports light/dark mode.
     - Loading, empty, error, degraded and LLM-unavailable states are all designed.
     - Production errors reach Sentry with PII scrubbed, and an uptime monitor pings `/healthz`.
     - The README shows the live link, architecture diagram, ablation table, eval method and honest notes on missed targets.

**Plans**: 17 plans in 12 waves. 05-00 gates on Phase 4 closure (verification passed, 04-13 summary, single Alembic head).

[Research](phases/05-grounded-agent-memory-mvp-launch/05-RESEARCH.md) · [UI contract](phases/05-grounded-agent-memory-mvp-launch/05-UI-SPEC.md) · [Plan audit](phases/05-grounded-agent-memory-mvp-launch/05-PLAN-AUDIT.md)

**Wave 1** *(gate)*

- [x] [05-00](phases/05-grounded-agent-memory-mvp-launch/05-00-PLAN.md) — Phase 4 closure and single Alembic head gate

**Wave 2** *(after Wave 1)*

- [x] [05-01](phases/05-grounded-agent-memory-mvp-launch/05-01-PLAN.md) — Chat and memory schema (0014), owned conversations API with job cards
- [x] [05-02](phases/05-grounded-agent-memory-mvp-launch/05-02-PLAN.md) — Strict tools, StructuredPref, cached prefix and budgeted run_tools
- [x] [05-03](phases/05-grounded-agent-memory-mvp-launch/05-03-PLAN.md) — Filter citations before displaying job facts
- [x] [05-09](phases/05-grounded-agent-memory-mvp-launch/05-09-PLAN.md) — Scrubbed backend Sentry and monitoring runbook

**Wave 3** *(after Wave 2)*

- [x] [05-13](phases/05-grounded-agent-memory-mvp-launch/05-13-PLAN.md) — Reversible memory effects over all preference fields and memory API
- [x] [05-15](phases/05-grounded-agent-memory-mvp-launch/05-15-PLAN.md) — Scrubbed web Sentry via same-origin tunnel

**Wave 4** *(after Wave 3)*

- [x] [05-04](phases/05-grounded-agent-memory-mvp-launch/05-04-PLAN.md) — Typed memory extraction and bounded context

**Wave 5** *(after Wave 4)*

- [x] [05-05](phases/05-grounded-agent-memory-mvp-launch/05-05-PLAN.md) — Run the bounded agent against real services

**Wave 6** *(after Wave 5)*

- [x] [05-06](phases/05-grounded-agent-memory-mvp-launch/05-06-PLAN.md) — Native SSE chat with rate limits and message bounds
- [x] [05-07](phases/05-grounded-agent-memory-mvp-launch/05-07-PLAN.md) — Evaluate ten grounded scenarios

**Wave 7** *(after Wave 6)*

- [x] [05-08](phases/05-grounded-agent-memory-mvp-launch/05-08-PLAN.md) — Build accessible chat with verified job cards

**Wave 8** *(after Wave 7)*

- [x] [05-10](phases/05-grounded-agent-memory-mvp-launch/05-10-PLAN.md) — Manage preferences, memories and erasure

**Wave 9** *(after Wave 8)*

- [x] [05-11](phases/05-grounded-agent-memory-mvp-launch/05-11-PLAN.md) — Theme and focus tokens across all routes

**Wave 10** *(after Wave 9)*

- [x] [05-14](phases/05-grounded-agent-memory-mvp-launch/05-14-PLAN.md) — Playwright + axe accessibility audit across the route matrix

**Wave 11** *(after Wave 10)*

- [x] [05-12](phases/05-grounded-agent-memory-mvp-launch/05-12-PLAN.md) — Local rehearsal, owner setup checkpoint, live production evidence

**Wave 12** *(after Wave 11)*

- [x] [05-16](phases/05-grounded-agent-memory-mvp-launch/05-16-PLAN.md) — Launch README and owner review of production evidence

**Cross-cutting constraints**

Scope all private data to the session. Use the gateway for every model call. Show only verified job facts. Preserve plain search through outages. Separate live evidence from simulated results.

**UI hint**: yes
**Research**: Yes. Run `/gsd:plan-phase --research-phase 5`: Anthropic streaming + strict tool use + `between_tools` thinking + prompt caching in one request; verify exact request shapes against live docs.

### Phase 6: Better Results & Launch Readiness

**Goal**: Users get a richer, deduplicated index whose order learns from their saves and skips, can open and trust each job, and the service is backed up and load-tested.
**Mode:** mvp
**Depends on**: Phase 5 (execution only; planned in parallel, chat and memory code excluded)
**Requirements**: ING-03, ING-10, SRCH-08, RANK-09, RANK-10, UI-10, UI-11, UI-15, SEC-08, OPS-07, OPS-08, OPS-09
**Success Criteria** (what must be TRUE):

  1. The index includes jobs extracted from the monthly HN "Who is hiring" thread. Cross-source duplicates show once, junior and senior roles at one company stay separate, and a duplicate is promoted when its canonical job expires.
  2. Saves and skips shift later results through the feedback vector without counting the same feedback twice, and results show diversity beyond the company cap.
  3. A user can page through results, open a job page with the full description and match breakdown, and read `/about` and `/privacy`.
  4. Impressions are recorded in batches when cards become visible.
  5. Daily backups run off the server and a restore has been performed and documented; `search_logs` stays within the storage budget; k6 shows 20 rps with p95 < 300 ms; CI runs `pip-audit` and `npm audit`.

**Plans**: 13 plans in 9 waves

Plans:

**Wave 1**

- [x] [06-00](phases/06-better-results-launch-readiness/06-00-PLAN.md) — Gate on Phase 5, assign migration numbers, record drift

**Wave 2** *(after Wave 1)*

- [x] [06-01](phases/06-better-results-launch-readiness/06-01-PLAN.md) — Promote duplicates on every expiry path; report merges and misses
- [x] [06-08](phases/06-better-results-launch-readiness/06-08-PLAN.md) — pip-audit and npm audit in CI with dated ignores

**Wave 3** *(after Wave 2)*

- [x] [06-02](phases/06-better-results-launch-readiness/06-02-PLAN.md) — HN "Who is hiring" source, cached and off by default
- [x] [06-03](phases/06-better-results-launch-readiness/06-03-PLAN.md) — Rocchio feedback vector with undo
- [x] [06-09](phases/06-better-results-launch-readiness/06-09-PLAN.md) — Encrypted off-site backups, restore drill script, runbook

**Wave 4** *(after Wave 3)*

- [x] [06-04](phases/06-better-results-launch-readiness/06-04-PLAN.md) — MMR before the company cap; offline evaluation decides defaults
- [x] [06-06](phases/06-better-results-launch-readiness/06-06-PLAN.md) — Job page with full description and match breakdown

**Wave 5** *(after Wave 4)*

- [x] [06-05](phases/06-better-results-launch-readiness/06-05-PLAN.md) — Prove cursor stability; recover from expired lists

**Wave 6** *(after Wave 5)*

- [x] [06-07](phases/06-better-results-launch-readiness/06-07-PLAN.md) — Batched impressions and click events for CTR@10

**Wave 7** *(after Wave 6)*

- [x] [06-10](phases/06-better-results-launch-readiness/06-10-PLAN.md) — Search log budget; load test with an ingest window

**Wave 8** *(after Wave 7)*

- [x] [06-11](phases/06-better-results-launch-readiness/06-11-PLAN.md) — /about and /privacy, checked against code

**Wave 9** *(after Wave 8)*

- [x] [06-12](phases/06-better-results-launch-readiness/06-12-PLAN.md) — Owner checkpoint, then live HN, restore drill and target load test (live 2026-12-24; OPS-09 load test on production hardware skipped)

**UI hint**: yes

### Phase 7: Accounts, Chat Extras & Memory

**Goal**: A returning user can keep their data under an account, and chat can build a profile, compare jobs and handle changed preferences.
**Mode:** mvp
**Depends on**: Phase 5, Phase 6
**Requirements**: SEC-02, PROF-05, AGENT-07, MEM-04
**Success Criteria** (what must be TRUE):

  1. A user can register with email + password and keep their guest data. Sign-up states that a forgotten password cannot be recovered.
  2. A user can build a profile through chat without a resume.
  3. A user can compare 2–3 jobs in chat, and ask for saved jobs and recommendations.
  4. Contradicting memories supersede older ones, which are kept for audit.

**Plans**: 5 plans in 4 waves (07-01 accounts API, 07-02 account pages, 07-03 memories, 07-04 chat tools, 07-05 launch)
**UI hint**: yes

### Phase 8: Public Evals, Observability & Launch Proof

**Goal**: Quality, health and real usage are measured and shown honestly.
**Mode:** mvp
**Depends on**: Phase 6, Phase 7
**Requirements**: EVAL-05, EVAL-07, EVAL-09, EVAL-10, UI-14, OPS-06, OPS-11, LNCH-02, LNCH-03
**Success Criteria** (what must be TRUE):

  1. A public `/evals` page shows results per git SHA: ≥ 30 personas, ≥ 25 agent scenarios, an LLM judge calibrated against ≥ 50 ratings by the owner with agreement reported, and resume-parse skills F1 and years-of-experience accuracy on ≥ 15 gold resumes.
  2. The admin dashboard shows ingest runs, index size by source, online metrics from impressions (save rate, CTR@10, skip rate, searches per session) and LLM cost per day.
  3. `/metrics` is scraped by Prometheus, and Grafana at `/grafana` (login required) shows provisioned-as-code dashboards for API, search, LLM, ingest and memory, with at least one alert rule.
  4. ≥ 20 real users and ≥ 100 logged interactions within 2 weeks of launch, a 2-minute demo video, and 3–5 ADRs.

**Plans**: 10 plans in 7 waves

Plans:

**Wave 1**

- [x] [08-01](phases/08-public-evals-observability-launch-proof/08-01-PLAN.md) — Count requests, searches, LLM calls and ingestion; serve `/metrics` inside the server
- [x] [08-04](phases/08-public-evals-observability-launch-proof/08-04-PLAN.md) — Grow the ranking eval to 30+ graded personas and set a new baseline

**Wave 2** *(after Wave 1)*

- [x] [08-02](phases/08-public-evals-observability-launch-proof/08-02-PLAN.md) — Roles set on the server; online metrics and `GET /api/admin/stats`
- [x] [08-03](phases/08-public-evals-observability-launch-proof/08-03-PLAN.md) — Prometheus, Grafana, alerts and container memory within 480 MB

**Wave 3** *(after Wave 2)*

- [x] [08-05](phases/08-public-evals-observability-launch-proof/08-05-PLAN.md) — Resume eval, 26 chat scenarios, one paid run of each (USD 0.60 cap for the phase)
- [x] [08-08](phases/08-public-evals-observability-launch-proof/08-08-PLAN.md) — The `/admin` page

**Wave 4** *(after Wave 3)*

- [x] [08-06](phases/08-public-evals-observability-launch-proof/08-06-PLAN.md) — Page for the owner to rate conversations; judge agreement report

**Wave 5** *(after Wave 4)*

- [x] [08-07](phases/08-public-evals-observability-launch-proof/08-07-PLAN.md) — Publish results per git SHA on `/evals`

**Wave 6** *(after Wave 5)*

- [x] [08-09](phases/08-public-evals-observability-launch-proof/08-09-PLAN.md) — Privacy page and README match the new results

**Wave 7** *(after Wave 6)*

- [ ] [08-10](phases/08-public-evals-observability-launch-proof/08-10-PLAN.md) — Owner checkpoint, deploy, live checks, demo video, sharing and the two-week count

**UI hint**: yes

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8. Frontend work in Phases 3–5 can overlap with backend work once the search endpoint exists.

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Foundations & Walking-Skeleton Deploy | 0/7 | Planned | - |
| 2. Live Jobs Index | 0/TBD | Not started | - |
| 3. Hybrid Search & Eval Baseline | 23/23 | Complete | 2026-12-21 |
| 4. Profiles, Ranking & Personalised Feed | 13/13 | Complete | 2026-12-22 |
| 5. Grounded Agent, Memory & MVP Launch | 17/17 | Complete | 2026-12-23 |
| 6. Better Results & Launch Readiness | 13/13 | Complete, OPS-09 open | 2026-12-24 |
| 7. Accounts, Chat Extras & Memory | 5/5 | Complete | 2026-12-24 |
| 8. Public Evals, Observability & Launch Proof | 9/10 | Live 2026-12-25. 08-10 waits for the owner: ratings, video, sharing | - |
