---
phase: 05-grounded-agent-memory-mvp-launch
audited: 2026-12-22
plans_checked: 12
plans_commit: d6d0324
result: issues_found
blockers: 6
warnings: 12
---

# Phase 5 plan audit

The 12 plans cover all 20 Phase 5 requirement IDs, their structure is valid (`gsd-sdk verify.plan-structure` passes for all 12) and the dependency graph is acyclic. Execution should still not start. Six blockers would stop the phase goal being met or would put the shared schema at risk. The most urgent: the plans were committed at 15:51 on 2026-12-22, and Phase 4 added migration `0013_resume_generation` three minutes later. Phase 4 is also still `human_needed`, and no plan has a hard gate for that.

## Dimension results

| Dimension | Result |
|---|---|
| 1 Requirement coverage | PASS. All 20 IDs appear in at least one plan's `requirements` field (table below) |
| 2 Task completeness | PASS structurally. WARNING on content: `read_first` is the same boilerplate everywhere, and every task in a plan lists the same `<files>` |
| 3 Dependencies | PASS. Acyclic, and each wave number is max(dependency waves) + 1. FAIL on the cross-phase gate (B1) |
| 4 Key links | PASS with a WARNING (W6: chat history to job cards) |
| 5 Scope | WARNING. 05-01 has 13 files of dense work. 05-09 has 15 (including lockfiles). 05-11 has 14 |
| 6 must_haves | PASS. Truths are observable. Several cannot be checked by the stated verify command (B5, W3, W4) |
| 7 Context compliance | No CONTEXT.md. Checked against SPEC.md and CLAUDE.md verdicts instead |
| 7b Scope reduction | FAIL (B3: reversible effects cover a subset of the ranking preference fields) |
| 7c Tier map | SKIPPED (no responsibility map) |
| 8 Nyquist | SKIPPED (`workflow.nyquist_validation: false`) |
| 9 Cross-plan data | WARNING (W6) |
| 10 CLAUDE.md | WARNING (W1 llm marker, W2 typed StructuredPref, W8 Sentry versus CSP) |
| 11 Research resolution | PASS (no open questions) |
| 12 Patterns | PASS. Plans cite 05-PATTERNS.md, though only generically |

Same-wave file overlap: none in wave 1 (01/02/03), wave 4 (06/07) or wave 6 (09/10). One caveat: 05-02 and 05-03 both create the new `backend/ranker/agent/` package, and neither lists `agent/__init__.py` (W11).

## Requirement coverage

| ID | Plans | Status |
|---|---|---|
| AGENT-01 | 02, 05 | Covered |
| AGENT-02 | 06, 08, 12 | Covered |
| AGENT-03 | 03, 05, 06, 07, 08 | Covered |
| AGENT-04 | 05, 07 | Covered |
| AGENT-05 | 03, 05, 07 | Covered |
| AGENT-06 | 05, 07 | Covered |
| AGENT-08 | 02, 05, 06, 08, 12 | Covered |
| AGENT-09 | 02, 12 | Covered (W7: prefix may be below the minimum cacheable length) |
| MEM-01 | 04 | Covered |
| MEM-02 | 01, 04 | Covered (W2) |
| MEM-03 | 04 | Covered |
| MEM-05 | 01, 04, 10 | Partial (B3) |
| MEM-06 | 01, 04, 05, 07, 10, 12 | Covered |
| EVAL-06 | 07, 12 | Covered |
| UI-07 | 06, 08, 11 | Covered |
| UI-09 | 01, 10, 11 | Covered |
| UI-12 | 11, 12 | Verification gap (B5) |
| UI-13 | 08, 10, 11 | Covered |
| OPS-05 | 09, 12 | Owner setup missing (B4) |
| LNCH-01 | 12 | Covered |

## Codebase spot-check (post Phase 4)

Exists as the plans assume: `services/preferences.merge_preferences`, `services/recommendations.load_context`, `services/interactions.record`, `search/service.search` + `SearchRequest`, `api/auth.require_user` (with the CSRF check), `services/erasure.OWNED_TABLES`, `llm/client.LLMGateway` (reserve/settle, fails closed on budget), the Sonnet `between_tools` thinking handling in `llm/providers/anthropic.py`, `llm/schemas.py` (which already has a no-dict schema walker), the `llm` pytest marker excluded by default, `web/src/lib/session.ts`, `components/search/{job-card,site-header,settings-sheet}.tsx`, `components/profile/preferences.tsx`, `deploy/Caddyfile` (`flush_interval -1` on `/api`, `encode` only on web), `/api/healthz`, the make targets test/lint/typecheck/web-check, and the npm scripts test/typecheck/gen:api.

Mismatches:

- `backend/migrations/versions/0013_resume_generation.py` exists (revision "0013", down "0012"). 05-01 hard-codes `0013_chat_memory.py` and "next free revision after 0012_feedback" (B2).
- There is no chat rate-limit bucket. `search/ratelimit.py` is search-only, yet SEC-04 is marked Verified with "guest: 20 chat messages/day" (B6).
- There is no Playwright or axe in `web/package.json`. Tests are vitest + jsdom only (B5).
- `web/src/proxy.ts` CSP is `connect-src 'self'`, so the browser Sentry SDK cannot reach the ingest host without a tunnel (W8).
- `.planning/phases/04-.../04-13-SUMMARY.md` does not exist. 04-VERIFICATION.md is `status: human_needed` and ROADMAP shows Phase 4 at 12/13.

## Blockers

**B1. [dependency_correctness] Unfinished Phase 4 is handled only in prose (all plans; wave 1: 05-01, 05-02, 05-03).**
Every objective says "Start after Phase 4 verification", but there is no gate task, no `depends_on`, and no Phase 4 summary in any `<context>`. 05-RESEARCH asks for the 04-05/07/08/09/13 summaries to be read, and B2 shows the drift has already happened. 04-VERIFICATION is `human_needed` (the production HTTPS guest flow is unchecked) and 04-13-SUMMARY is missing.
Fix: add a blocking `checkpoint:human-verify` (or an auto precondition task) at the start of each wave-1 plan, or a new 05-00 plan. It should assert that 04-VERIFICATION status is `passed` (or carries a recorded owner override), that 04-13-SUMMARY.md exists, and that `alembic heads` returns a single head. Add `@.planning/phases/04-.../04-{05,07,08,09,13}-SUMMARY.md` and 04-VERIFICATION.md to the `<context>` of 05-01, 05-02, 05-04, 05-05 and 05-10.

**B2. [key_links / codebase] Migration revision collision (05-01, tasks 1–2).**
`files_modified` and the action name `0013_chat_memory.py` and chain it after `0012_feedback`, but `0013_resume_generation` already holds revision "0013" with down_revision "0012". Followed literally, this creates two Alembic heads, and `alembic upgrade head` fails in CI and in deploy.
Fix: rename to `0014_chat_memory.py` with `down_revision = "0013"`, update `files_modified`, and add an `alembic heads` single-head assertion to the verify.

**B3. [scope_reduction] Reversible memory effects cover only part of the preference fields ranking uses (05-01 task 2; affects 05-04, 05-10).**
The action restricts typed effects to "city, work mode, salary, stage and skill". `Preferences` also has `exclude_industries`, `include_industries`, `disliked_companies`, `seniority`, `target_roles` and `employment_types`, and RANK-06 penalties read excluded industry, avoided stage and disliked company. SPEC §12.5's canonical scenario ("no fintech") produces an industry exclusion. As planned, that memory would either have no deterministic effect or have one that cannot be reverted, which breaks MEM-05 ("deleting a memory also reverts the preference effect it created") and MEM-06.
Fix: define the effect type over every list or scalar field of `Preferences` (at minimum add exclude/include industry, disliked company, seniority, target role and employment type). Add a 05-01 test that a deleted "no fintech" memory restores baseline order, and add a matching 05-07 scenario.

**B4. [task_completeness / checkpoints] Owner-only launch actions are inside `type="auto"` tasks (05-12 task 1; 05-09 task 2).**
05-12 task 1 must deploy through "the authorized deployment path", run live paid LLM scenarios and the judge, and confirm a "scrubbed Sentry receipt and active uptime monitor". Creating the Sentry project and DSN, setting production secrets, creating the uptime monitor and its alert contact, and approving live LLM spend all need the owner. Only task 3 is a checkpoint. 05-09 is `autonomous: true` yet says "enable only through authorized operational access".
Fix: insert a `checkpoint:human-action` (gate=blocking) before 05-12 task 1 for the Sentry DSN (backend + web) in production env, the uptime monitor on `https://<host>/api/healthz` every 5 min, approval of the live-spend ceiling, and deploy authorisation. Split 05-12 task 1 into an auto rehearsal (local gates) and a post-checkpoint live run. Keep 05-09 autonomous, limited to code and docs.

**B5. [verification_derivation] Real-browser accessibility audit has no browser tooling and an unverifiable acceptance (05-11 task 2; also 05-08 task 2).**
UI-12 and roadmap criterion 5 need no horizontal scroll at 360 px, AA contrast, 200% zoom and keyboard flow on six routes in both themes. The task is `type="auto"`, its only automated verify is `vitest theme.test.tsx` on jsdom (which has no layout or contrast engine), and the repo has no Playwright or axe. "The responsive UI matrix" in 05-08/05-10/05-11 verification is not defined anywhere. As written, the acceptance cannot be met by the executor or proven by the verify command.
Fix: either add `@playwright/test` + `@axe-core/playwright` (add `web/package.json`, the lockfile and `web/e2e/a11y.spec.ts` to `files_modified`) with a spec that loops over routes × {360, 768, 1280} × {light, dark} and asserts `scrollWidth <= innerWidth` plus zero axe violations at AA, or convert task 2 to `checkpoint:human-verify` with a recorded evidence table in `docs/evals/accessibility.md`. Remove the jsdom-unverifiable layout claims from 05-08 task 2 or move them to the same Playwright spec.

**B6. [requirement / budget] No chat rate limit or message bounds (05-06 task 1).**
SEC-04 (marked Verified) requires guests to get 20 chat messages/day and signed-in users 100/day, returning 429 in the standard shape, and SPEC §14.4 caps messages at 2,000 chars and conversations at 50 messages. `search/ratelimit.py` only has search buckets. 05-06 says "rate limits, bounds" with no values and no test. With the default `llm_monthly_budget_usd = 5.0` and up to 6 Sonnet rounds plus extraction per message, one guest can exhaust the monthly budget and turn chat off for everyone.
Fix: in 05-06 task 1, add a `chat:g:{gid}` daily bucket (plus the IP bucket) in `search/ratelimit.py` (add it to `files_modified`), enforce 2,000 chars and 50 messages per conversation before any reservation, and add tests for the 21st message → 429, the oversize body → 422, and no `llm_calls` row written on rejection.

## Warnings

- **W1 [claude_md] 05-02 task 2, 05-07 task 2, 05-12 task 1.** The live probe, live eval and judge are called "opt-in" but never use `@pytest.mark.llm`. Fix: name the marker and add a default-run assertion that no network or provider client is constructed.
- **W2 [claude_md verdict #3] 05-04 task 1.** The plan says "typed memories" but does not name a nested `StructuredPref` model or forbid `dict`. SPEC §9.4 still shows `structured: dict | None`. Fix: specify `MemoryExtraction`/`MemoryOp` with a typed `StructuredPref` (exclude_industry, avoid_stage, dislike_company, …) and run the existing `llm/schemas.py` no-dict walker on it in tests.
- **W3 [verification] 05-09.** The acceptance cites `cd web && npm test -- monitoring.test.ts`, but `<verify>` runs only backend pytest. 05-06 lists `web/src/lib/api-contract.test.ts` but verifies backend only. Fix: add the web commands to `<verify>`.
- **W4 [verification] 05-08, 05-10, 05-11.** `npm test -- <file> --passWithNoTests=false` is appended to a script that already contains `--passWithNoTests`, so a filter that matches nothing may still exit 0. Fix: call `npx vitest run <file>` directly.
- **W5 [budget] 05-02, 05-05, 05-04.** There is no test for budget exhaustion mid-turn (reservation refused at round N > 1), nor for memory extraction when the budget is exceeded. Fix: add tests that the stream ends with `error{code:"llm_unavailable"}`, keeps already-verified cards, writes nothing twice, and that extraction is dropped or deferred without blocking the turn.
- **W6 [data contract] 05-01 task 1, 05-08.** `GET /conversations/{id}` must return "messages with job cards" (SPEC §13.5) so that reloaded `[[job:ID]]` markers resolve. 05-01 stores "minimal tool snapshots" but does not say the detail response includes card payloads. Fix: state the response shape and test that markers resolve after a reload.
- **W7 [AGENT-09] 05-02.** A short system.md plus 4 tools may fall below the model's minimum cacheable prefix, so the cache never activates. Fix: assert in the fake-capture test that the static prefix token estimate meets the documented minimum, or consolidate static rules above the breakpoint.
- **W8 [claude_md / OPS-05] 05-09.** The CSP `connect-src 'self'` in `web/src/proxy.ts` blocks browser Sentry. Fake transports will not catch this. Fix: use the Sentry Next `tunnelRoute` (in `next.config.ts`) or add the ingest origin to `proxy.ts`, and test the CSP string.
- **W9 [scope] 05-01 (13 files, migration + 5 services + 2 routers + erasure + SDK regen in 2 tasks), 05-11 (14 files), 05-09 (15 including lockfiles).** Fix: split 05-01 into storage/erasure/conversations and reversible-effects/memory-API plans.
- **W10 [task specificity] all plans.** `read_first` is identical boilerplate, `<files>` is the same for both tasks in a plan, and `acceptance_criteria` duplicates `done`. Fix: list the concrete files and functions per task (for example 05-05 task 1 should read `search/service.py:search`, `services/interactions.py:record`).
- **W11 [parallel safety] 05-02 / 05-03 (wave 1).** Both create the `backend/ranker/agent/` package, and neither lists `agent/__init__.py`. Fix: assign it to one plan's `files_modified`.
- **W12 [semantics] 05-05 task 1.** "Scope detail and save to returned IDs" is stricter than SPEC §11.2 (`get_job_details(job_id)`), so a user-named job ID would be refused. This is acceptable if intended. Fix: document the deviation and cover it in a 05-07 scenario.

## Info

- 05-09 depends on 05-08 although Sentry does not need the chat UI. It could run in wave 1 for more parallelism.
- The README live link is `topfit.duckdns.org`, a shared dynamic-DNS subdomain. The single-origin Caddy setup avoids the cookie problem CLAUDE.md warns about, but LNCH-01 notes should state it.
- 05-07 uses `evals/data/agent_scenarios.jsonl`, while SPEC §12.1 names `agent_scenarios.yaml`. Record the deviation.

## Structured issues

```yaml
issues:
  - {plan: "05-01,05-02,05-03", dimension: dependency_correctness, severity: blocker, description: "Phase 4 is human_needed and 04-13-SUMMARY is missing; the plans have no gate and no Phase 4 summaries in context", fix_hint: "Add a blocking precondition checkpoint and @-reference the 04 summaries and 04-VERIFICATION"}
  - {plan: "05-01", task: 1, dimension: key_links_planned, severity: blocker, description: "0013_chat_memory after 0012 collides with the existing 0013_resume_generation (two heads)", fix_hint: "Use 0014_chat_memory with down_revision 0013 and assert a single alembic head"}
  - {plan: "05-01", task: 2, dimension: scope_reduction, severity: blocker, description: "Reversible effects omit industry, company, seniority, role and employment fields used by ranking; deleting 'no fintech' cannot revert", fix_hint: "Cover all Preferences fields and add a revert test"}
  - {plan: "05-12", task: 1, dimension: task_completeness, severity: blocker, description: "Deploy, Sentry DSN, uptime monitor and live-spend approval are inside an auto task", fix_hint: "Add a checkpoint:human-action before the live run"}
  - {plan: "05-11", task: 2, dimension: verification_derivation, severity: blocker, description: "Real-browser 360px/contrast audit has no Playwright/axe and only a jsdom verify", fix_hint: "Add a Playwright+axe spec or convert to checkpoint:human-verify"}
  - {plan: "05-06", task: 1, dimension: requirement_coverage, severity: blocker, description: "No chat rate limit (SEC-04 20/day guest) or 2000-char/50-message bounds; one guest can drain the $5 budget", fix_hint: "Add a chat bucket, bounds and tests that reject before reservation"}
  - {plan: "05-02,05-07,05-12", dimension: claude_md_compliance, severity: warning, description: "Live LLM paths are not under @pytest.mark.llm", fix_hint: "Mark them and assert no provider calls by default"}
  - {plan: "05-04", task: 1, dimension: claude_md_compliance, severity: warning, description: "Typed StructuredPref and no-dict schema check are not specified", fix_hint: "Name the model and run the llm/schemas.py walker on it"}
  - {plan: "05-09,05-06", dimension: verification_derivation, severity: warning, description: "Web tests are cited but not in verify", fix_hint: "Add npm/vitest commands to verify"}
  - {plan: "05-08,05-10,05-11", dimension: verification_derivation, severity: warning, description: "--passWithNoTests=false appended to a script with --passWithNoTests", fix_hint: "Use npx vitest run <file>"}
  - {plan: "05-02,05-04,05-05", dimension: requirement_coverage, severity: warning, description: "No mid-turn budget exhaustion or extraction-over-budget tests", fix_hint: "Add the tests"}
  - {plan: "05-01", task: 1, dimension: cross_plan_data_contracts, severity: warning, description: "Conversation detail does not specify job card payloads for reload", fix_hint: "Define the response shape and test"}
  - {plan: "05-02", dimension: requirement_coverage, severity: warning, description: "Cache prefix may be below the minimum cacheable length", fix_hint: "Assert the prefix size"}
  - {plan: "05-09", dimension: claude_md_compliance, severity: warning, description: "CSP connect-src 'self' blocks browser Sentry", fix_hint: "Use tunnelRoute or update proxy.ts CSP"}
  - {plan: "05-01,05-09,05-11", dimension: scope_sanity, severity: warning, description: "13-15 files per plan; 05-01 dense", fix_hint: "Split 05-01"}
  - {plan: "all", dimension: task_completeness, severity: warning, description: "Boilerplate read_first; identical files per task", fix_hint: "Make them task-specific"}
  - {plan: "05-02,05-03", dimension: dependency_correctness, severity: warning, description: "agent/__init__.py is unowned by either wave-1 plan", fix_hint: "Assign it to one plan"}
  - {plan: "05-05", task: 1, dimension: context_compliance, severity: warning, description: "get_job_details restricted to returned IDs deviates from SPEC", fix_hint: "Document it and add a scenario"}
```

## Recommendation

Return to the planner. Fix B1–B6. B2 and B3 are small edits to 05-01. B4 and B5 need new checkpoint or tooling tasks. B6 is an addition to 05-06. Do not start execution until Phase 4's production check is closed or overridden by the owner.

---

## Re-check (2026-12-22, revised plans 05-00 to 05-16)

**Result: no blockers; 7 warnings.** I re-read all 17 plans and the updated ROADMAP. Phase 4 is closed (6dd61b3): 04-VERIFICATION.md says `status: passed`, 04-13-SUMMARY.md exists, and `uv run alembic heads` prints `0013 (head)`, so the 05-00 gate passes as written.

### Mechanical checks

| Check | Result |
|---|---|
| Frontmatter, waves, depends_on | PASS. 17 plans in 12 waves. Every dependency exists, each wave = max(dependency waves) + 1, and the graph is acyclic (01: [00]; 02, 03, 09: [00]; 13: [01, 02]; 15: [09]; 04: [13, 02]; 05: [03, 04]; 06: [05, 09]; 07: [05]; 08: [06, 15]; 10: [08, 13]; 11: [10]; 14: [11, 15]; 12: [07, 14, 15]; 16: [12]) |
| Same-wave file overlap | PASS. None in wave 2 (01/02/03/09), wave 3 (13/15) or wave 6 (06/07). Files shared across waves are ordered by dependency: settings.py and .env.example (09 then 06); package.json (15, 08, 14); ci.yml (15, 14); api/__init__.py, openapi.json and web/src/lib/api (01, 13, 06); site-header.tsx (08, 11, 14) |
| Requirement coverage | PASS. All 20 IDs are covered and nothing extra was added. 05-00 claims MEM-02 only nominally, and says so |
| Task fields | PASS. All 31 tasks (including the two checkpoints) have read_first, action, acceptance_criteria, verify and done. read_first and files are now task-specific |
| Code paths referenced | PASS (spot-checked): `require_user` and `BrowserBoundary` (api/auth.py), `_job_result` (search/service.py:152), `error_envelope`, `RateLimited` and `use_error_envelope_in_openapi` (api/errors.py), `openapi_export --check`, web/openapi-ts.config.ts, `TaskDeferred`, `enqueue` and `build_handlers`, `lint_schema`, `SearchFilters`, the nh3 helper in ingest/normalize/html.py, `users.is_guest`, `llm_provider` Literal, the `eval_app` typer group, the `ranker` script, `export function proxy` with `connect-src 'self'`, the "Build and push web" step at ci.yml:334, the Dockerfile builder stage, `zod` in package.json, and the vitest `environment: "node"` config. The pinned versions exist on npm: @sentry/nextjs 11.29.0 (peer next ^16), eventsource-parser 4.1.3, @playwright/test 1.66.1, @axe-core/playwright 4.14.1 |
| recommendations.py constraint | PASS. Only 05-13 lists it. Its action says to pull first, change only the preference-loading call in `load_context`, and not touch or depend on the salary computation |

### Disposition of the original findings

| ID | Status | Evidence |
|---|---|---|
| B1 | Resolved | 05-00 is an automated gate (status passed, 04-13-SUMMARY present, a single head at 0013), and every wave-2 plan depends on it. The Phase 4 summaries are in the context of 01, 02 and 13 |
| B2 | Resolved | 05-01 uses `0014_chat_memory.py` with `down_revision = "0013"`, and its verify asserts `0014 (head)` and a single head |
| B3 | Resolved | 05-13 gives effects to all 11 `Preferences` fields (the CHECK constraint in 05-01 lists them). A field-set test is built from `Preferences.model_fields`. There are order-restore tests for "no fintech" and "no early-stage", and the explicit-edit and replay guards are kept |
| B4 | Resolved | 05-12 task 2 is a blocking `checkpoint:human-action` (Sentry DSNs, CI secret, uptime monitor, spend ceiling, deploy SHA) before the live task 3. 05-16 task 2 is a blocking human-verify. 05-09 is limited to code and docs |
| B5 | Resolved | 05-14 adds Playwright + axe with a route × state × {360, 768, 1280} × theme matrix, overflow, 200% zoom, keyboard and layout checks, `make web-a11y` and a CI step. 05-08's layout claims are deferred to 05-14 |
| B6 | Resolved | 05-06: `chat:g:`/`chat:u:`/`chat:ip:` daily buckets (20/100/200), a 2000-character limit (422), 50 messages per conversation (409), and tests that each rejection writes no `llm_calls` row and sends no provider request |
| W1 | Resolved | `pytest.mark.llm` live files in 05-02 and 05-07, with "deselected" checks in verify |
| W2 | Resolved | `StructuredPref` in llm/schemas.py mirrors `Preferences`. `MemoryExtraction` has no dict field, and `lint_schema == []` is asserted |
| W3 | Resolved | Web tests are in verify for 05-06, 05-08, 05-10, 05-11 and 05-15 |
| W4 | Resolved | `npx vitest run <file>` everywhere |
| W5 | Resolved | Round-2 refusal (05-02), extraction deferral with no writes (05-04), mid-turn keep-cards and interrupted status (05-05) |
| W6 | Resolved | `ConversationDetail.jobs` / `closed_job_ids` via `search.service.job_cards`, with a reload-marker test (05-01, 05-08) |
| W7 | Partly resolved | Prefix-size test plus a live probe that fails on zero cache reads. See R3 |
| W8 | Resolved | 05-15 uses `tunnelRoute: "/monitoring"`, leaves proxy.ts unchanged, and has a CSP test |
| W9 | Resolved | 05-01 was split (05-13). The largest plan is 05-14 with 14 files, mostly tooling |
| W10 | Resolved | Task-specific read_first and files |
| W11 | Resolved | 05-02 owns `agent/__init__.py`, and 05-03 asserts it does not create it |
| W12 | Resolved | `get_job_details` is open to any active ID (as in SPEC). `save_job` is restricted to conversation IDs plus save intent. Documented in 05-07 docs/evals/agent.md |

### New warnings (fix recommended; execution can proceed)

- **R1 [key_links] 05-13 task 1.** The interface note says `load_context` feeds `merge_preferences`. In fact `merge_preferences` is called from `services/interactions.load_feedback` (interactions.py:57), which re-reads the stored baseline. With only `load_context` changed, ranking uses effective preferences, but skip-signal inference (`FeedbackState.avoided_*` and `preference_hash`) still works from the baseline. Example: a memory that adds Pune does not cancel an inferred Pune avoidance from an earlier wrong_location skip. Fix: add `backend/ranker/services/interactions.py` to 05-13 and have `load_feedback` merge over `effective_preferences`. This needs no further change to recommendations.py.
- **R2 [data contract] 05-13 task 1.** Only `delete_memory` recomputes `user_profiles.profile_hash`. `add_memory` (from the chat tool and from extraction) and `reconcile_explicit_edit` do not. `profile_hash` is the feed-cursor validity key (search/service.py:279) and part of the rerank cache key (recommendations.py:207), so after a memory is added, an open cursor keeps paging the old ranking and cached rerank scores are reused. Fix: recompute the hash in the same transaction in `add_memory` and `reconcile_explicit_edit`, and assert the hash changes in the per-field add test.
- **R3 [AGENT-09] 05-02 task 1.** `CACHE_MIN_PREFIX_TOKENS = 512` for claude-sonnet-5-5 and claude-haiku-5-5 is the planner's reading of the docs. This audit could not confirm it, and earlier Claude generations needed 1024–4096 tokens. The prefix is sized only to ≥ 768 estimated tokens, so if the real minimum is higher, caching silently stays off and the failure only shows up in 05-12's paid live probe. Fix: cite the doc URL and quote in chat-provider.md, or size the static prefix to clear ≥ 1.5 × 1024 so a stricter minimum doesn't defer the failure to launch.
- **R4 [scope / test] 05-11 task 2.** Its colour-scan test covers all of `web/src/components/**` (outside ui/), but `web/src/components/search/search-hero.tsx` (lines 115 and 124: `hover:bg-white/10`, `bg-white/15`) matches the inventory pattern and is not in `files_modified`. The test will fail unless an unlisted file is edited. Fix: add search-hero.tsx to 05-11 or allow-list the hero's intentional on-dark overlays.
- **R5 [gate robustness] 05-00 task 1.** The acceptance "`git status --porcelain -- backend web` is empty" fails spuriously if the parallel salary-fix session has uncommitted work in backend/. Fix: record `git status --porcelain` before and after, and require them to be identical.
- **R6 [docs] ROADMAP.md progress table.** Lines 482–483 still show Phase 4 "12/13 In progress" and Phase 5 "0/12". They should be 13/13 Complete and 0/17.
- **R7 [coordination] 05-01 task 2.** It adds `job_cards` to `backend/ranker/search/service.py`, which the salary-fix session also touched (c04c933). This is not covered by the recommendations.py rule, but the 05-01 executor should pull and rebase before editing service.py.

### Verdict

All six blockers and all twelve original warnings are resolved (W7 partly; see R3). The revision adds no new blockers. The seven warnings above are small and local. R1 and R2 are the ones worth fixing before 05-13 runs, because they affect how consistent memory effects are with feedback and caching.
