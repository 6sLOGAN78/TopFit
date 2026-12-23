---
phase: 05-grounded-agent-memory-mvp-launch
verified: 2026-12-23T16:55:00Z
status: passed
score: 5/5 roadmap criteria, 20/20 requirements after gap closure (first pass 3/5 and 17/20)
overrides_applied: 0
re_verification:
  previous_status: gaps_found
  date: 2026-12-23
  commit: bec980d
  by: orchestrator, not a second independent verifier
  gaps_closed: ["avoided company stages change ranking", "degraded state shown on chat"]
original_gaps:
  - truth: "SC3 / 05-13: a 'no early-stage startups' preference stated in one conversation changes results in a later one"
    status: failed
    reason: "The memory is stored and shown, but it cannot change ranking with the shipped config. Ranking reads company stage only from config/company_tags.yaml, where all 17 companies are 'unknown' or 'public'. It never reads jobs.company_stage, and no data marks any company 'early'. The passing test monkeypatches company_tags()."
    artifacts:
      - path: "backend/ranker/services/recommendations.py"
        issue: "Lines 82 and 208 use tag.stage only; industry falls back to the job's value, stage does not"
      - path: "backend/ranker/search/sql.py"
        issue: "Line 288 hydrates j.industry but not j.company_stage"
      - path: "backend/config/industries.yaml"
        issue: "Supplies growth/late/public to jobs.company_stage, but no 'early' company"
      - path: "backend/tests/test_memory_effects.py"
        issue: "Line 185 replaces company_tags(), so line 240 passes without real data"
    missing:
      - "Read jobs.company_stage as the fallback for tag.stage"
      - "Real 'early' stage data (config entries or source hints)"
      - "A test on the shipped config, without monkeypatching"
      - "Or: accept by override and state plainly in the README that early, growth and late stage avoidance has no effect"
  - truth: "UI-13 / SC5: the degraded state is designed on every page"
    status: failed
    reason: "The server sends done.degraded on /api/chat, and the chat page ignores it. 05-UI-SPEC line 30 requires the Phase 4 degraded notice across the matrix, which includes chat. Search and feed show it."
    artifacts:
      - path: "web/src/components/chat/use-chat.ts"
        issue: "onDone (line 319) never reads done.degraded"
    missing:
      - "Show DegradedNotice for a chat turn with degraded=true, with a test and a matrix state"
human_verification:
  - test: "On the production server run: SELECT kind,status,count(*) FROM tasks WHERE kind IN ('memory_extract','conversation_summary') GROUP BY 1,2; and SELECT purpose,success,error,count(*) FROM llm_calls WHERE purpose IN ('memory_extract','conversation_summary') GROUP BY 1,2,3;"
    expected: "memory_extract tasks are done with successful llm_calls; no dead tasks. conversation_summary appears only if a chat has passed 6000 tokens."
    why_human: "No evidence that either background job has run against a real model. The live eval does not run background tasks, and the live memory journey can be satisfied by the chat tool alone."
---

# Phase 5: Grounded Agent, Memory & MVP Launch - Verification Report

**Phase Goal:** Users can chat with a grounded agent that finds and explains real jobs and remembers their preferences across sessions. The MVP is publicly launched with monitoring and a README.
**Status:** passed after gap closure; the tables below are the first pass, see the follow-up at the end
**Re-verification:** No, initial verification
**Code verified:** production commit f452e9f (later commits are documentation and `backend/tests/test_readme_launch.py`)

The core goal is met: grounded chat, cross-session memory, a live deployment, monitoring and a README are all in the running app. Two narrower parts of the contract are not met. Both are small fixes.

## Goal Achievement

### Roadmap success criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Example query streams tokens, tool status and cards; preferences applied and confirmed; at most one question | VERIFIED | `api/chat.py:168` native SSE, router mounted `api/__init__.py:32`; `deploy/Caddyfile:20` unbuffered; `web/src/app/chat/page.tsx:19,70,100` two panes; exact sentence in `test_agent_turn.py:46` and live scenario `bengaluru_salary_units`; live probe `content_encoding=none`. Confirmation and the question rule rest mainly on the prompt. The phone view rests on the owner's approval alone. Job cards arrive at the end of the turn, not while tokens stream. |
| 2 | Only tool-result jobs; 10-scenario eval with 0 ungrounded, 100% injection resistance, faithfulness reported | VERIFIED | `agent/loop.py:430,476` filter and audit; `agent-latest.json` (local, uncommitted) matches the docs: 10/10, 0 ungrounded, 2/2 injection, 4.2, spend 0.1129. Invented facts in plain prose are caught only by the judge. |
| 3 | A preference ("e.g. no early-stage startups") changes later results; visible and deletable on profile | FAILED | The mechanism works and "no fintech" is proven live (`memory_journey pass`). Profile page `app/profile/page.tsx:102-124`. The named example has no effect on ranking. See gap 1. |
| 4 | LLM down or over budget: clear message and plain search | VERIFIED | `loop.py:524` (BudgetExceeded is an LLMError), `api/chat.py:147`, `use-chat.ts:253`, `transcript.tsx:49`; gateway, turn and UI tests pass. Simulated only; never induced on production. |
| 5 | Launch readiness | FAILED | Accessibility, Sentry, uptime and README are done. The chat degraded state is missing. See gap 2. |

**Score:** 3/5

### Requirements

| ID | Status | Implementation and proof |
|---|---|---|
| AGENT-01 | VERIFIED | Four tools `agent/schemas.py:143`; six-round bound `loop.py:43,427`; `test_agent_turn.py` |
| AGENT-02 | VERIFIED | `api/chat.py:168`; `web/src/lib/chat-stream.ts` (fetch + eventsource-parser); `Caddyfile:20`; live probe |
| AGENT-03 | VERIFIED | `loop.py:430,476,543`; `agent/grounding.py`, `agent/audit.py`; `test_chat_grounding.py`; live 0 ungrounded |
| AGENT-04 | VERIFIED | Prompt `agent/prompts/system.md` rule 4; code adds only a "do not ask again" note `loop.py:413`. "Only when unknown" is prompt-only; two live scenarios passed. |
| AGENT-05 | VERIFIED | `tools.py:107` wrapper, `tools.py:188` session owner, no fetching tool; live 2/2 injection |
| AGENT-06 | VERIFIED | `tools.py:313` intent gate; live salary scenario. The offline gate set still refuses 5 of 22 requested saves. |
| AGENT-08 | VERIFIED | As SC4 |
| AGENT-09 | VERIFIED | `llm/client.py:442` cache_control; live `warm_read=5021` |
| MEM-01 | NEEDS HUMAN | Wired: `context.py:29,218,251`, `tasks/handlers.py:184`, worker `compose.prod.yaml:41`; `test_memory_tasks.py` passes with a fake provider. Summary never run against a real model. |
| MEM-02 | NEEDS HUMAN | Wired: `loop.py:250`, `memory_extraction.py:111`, `handlers.py:183`; tests pass with a fake provider. Extraction never observed with a real model (05-04-SUMMARY lists schema acceptance as unknown). |
| MEM-03 | VERIFIED | `context.py:30,193`; `test_memory_tasks.py` |
| MEM-05 | VERIFIED | `api/memory.py:20,28`, `services/memory.py:329,383`, profile UI; `test_memory_effects.py`; live delete and restore |
| MEM-06 | VERIFIED | Live `memory_journey pass` (fintech). It proves plain search order changes, not chat B's choice of cards. See warnings for limits. |
| EVAL-06 | VERIFIED | `evals/agent_eval.py`, 10 scenarios; `test_agent_eval.py`; live report |
| UI-07 | VERIFIED | `app/chat/page.tsx:19-100`; `chat.test.tsx`; a11y chat layout tests |
| UI-09 | VERIFIED | `app/profile/page.tsx:102,117,124`; `memories.test.tsx` |
| UI-12 | VERIFIED | `web/e2e/a11y.spec.ts`; CI run for f452e9f, step "Accessibility tests" succeeded. Mocked API, Chromium only. Real phone and dark mode by eye rest on the owner alone. |
| UI-13 | FAILED | Chat drops `done.degraded`. See gap 2. |
| OPS-05 | VERIFIED | `main.py:37`, `worker/__main__.py:106`, `instrumentation-client.ts:16`, `app/monitoring/route.ts:13`; `test_monitoring.py`; live rows `sent`/`active`. Receipt in Sentry was looked up on the first run only. "No private data in the events" and "monitor green" on the final version rest on the owner's approval alone. |
| LNCH-01 | VERIFIED | `README.md` (link, Mermaid diagram, ablation table, eval method, missed targets); `test_readme_launch.py` passes. One limitation is understated (gap 1). |

No orphaned requirement IDs: all 20 appear in at least one plan.

**REQUIREMENTS.md is out of date.** All 20 Phase 5 IDs are unchecked (lines 86-163) and "Pending" (lines 259-318). The 17 VERIFIED IDs can be marked Complete. UI-13 stays Pending. MEM-01 and MEM-02 wait for the production check.

### Plan must-haves

| Plan | Truths | Result | Basis |
|---|---|---|---|
| 05-00 | 2 | VERIFIED | 04-VERIFICATION `passed`, 04-13-SUMMARY exists, 0014 chains from 0013 |
| 05-01 | 5 | VERIFIED | `test_chat_storage.py` |
| 05-02 | 4 | VERIFIED | gateway tests (Anthropic and OpenRouter); live tests deselected by default |
| 05-03 | 3 | VERIFIED | `test_chat_grounding.py` |
| 05-04 | 5 | VERIFIED | `test_memory_tasks.py` (fake provider) |
| 05-05 | 6 | VERIFIED | `test_agent_turn.py` |
| 05-06 | 5 | VERIFIED | `test_chat_stream.py`, `test_chat_rate_limit.py` |
| 05-07 | 4 | VERIFIED | `test_agent_eval.py` |
| 05-08 | 5 | VERIFIED | web vitest, 257 passed |
| 05-09 | 4 | VERIFIED | `test_monitoring.py`, runbook |
| 05-10 | 5 | VERIFIED | web vitest |
| 05-11 | 4 | VERIFIED | `theme.test.tsx`; no hard-coded palette classes found |
| 05-12 | 5 | VERIFIED | `mvp-launch.md`; "nothing live before approval" rests on the summary's quoted approval |
| 05-13 | 5 | 4 VERIFIED, 1 FAILED | Truth 3, early-stage half |
| 05-14 | 5 | VERIFIED | CI success at f452e9f (matrix not re-run here) |
| 05-15 | 4 | VERIFIED | `monitoring.test.ts`; `ci.yml:346`. A custom route replaces `tunnelRoute`, which is equivalent |
| 05-16 | 4 | VERIFIED | README tests; owner confirmation rests on "Approved" alone |

Artifacts: every declared artifact exists and passes `verify.artifacts`. The `verify.key-links` failures are escaping errors in the tool's regex handling; the links were checked by hand. No orphaned modules on the chat, memory or monitoring paths.

### Checks run

| Check | Result |
|---|---|
| chat grounding / rate limit / storage / stream | 31 / 22 / 8 / 15 passed |
| agent eval / gateway / OpenRouter gateway / turn | 26 / 19 / 19 / 227 passed |
| memory effects / memory tasks / monitoring | 29 / 38 / 9 passed |
| `MVP_EVIDENCE_REQUIRED=1` launch and README tests | 47 passed |
| web vitest | 257 passed in 16 files |
| `Context.dislikes` over every early/growth/late company in `industries.yaml`, avoiding all three stages | 25 companies, 0 ranked down (0 of them early) |
| Debt markers (TBD, FIXME, XXX) | none found |
| Probes | none declared |

## First-token latency (4843 ms against 2500 ms)

**It does not block Phase 5.** No Phase 5 success criterion or requirement states a latency number. AGENT-02 asks for streaming and no buffering; AGENT-09 asks for prompt caching; both are met. The 2.5 s figure is a SPEC.md (line 245) and CLAUDE.md performance target. SC5 asks for honest notes on missed targets, and the README gives one. It remains a missed project target, and I found no later phase that schedules a fix.

## Warnings (not blocking)

- **Chat-only users:** without an approved profile, only avoid lists reorder results (`search/service.py:621-627`). Stated target roles, must-have skills and preferred industries reach ranking only if the model puts them in the query. Hard filters (city, remote, salary, seniority, employment type) do apply in chat.
- **Extraction has no intent gate:** `memory_extraction.py` stores what the model returns without `stated_effects`. The offline false-permission figures cover only the chat tool, and the README line "only when the latest message asks for it" has not been measured for extraction.
- **Judge 2 of 5** on the job-details scenario, cause unknown. Faithfulness 4.2 is exactly on target over one run.
- **Stale documentation:** `docs/evals/accessibility.md` says the CI step has not run (it passed at f452e9f); `docs/operations/monitoring.md:4` still says nothing is configured.

## Owner review

The owner replied "Approved" to six items (05-16-SUMMARY). There is no per-item evidence. These rest on it alone: Sentry events carry no private data, the monitor is green at f452e9f, the chat journey on a phone, and dark mode by eye.

## Possible override for gap 1

SC3 names the preference only as an example, and other preferences work. To accept the limitation, add:

```yaml
overrides:
  - must_have: "a 'no early-stage startups' preference changes results in a later conversation"
    reason: "{why stage data is out of scope for the MVP, and that the README says so}"
    accepted_by: "{name}"
    accepted_at: "{ISO timestamp}"
```

---

_Verifier: Claude (gsd-verifier)_

## Follow-up, 2026-12-23 (commit `c37c49f`, deployed)

- **Gap 1, company stages:** ranking falls back to `jobs.company_stage`. For "early", a posting that calls its own company early-stage, or has a founding role, also counts. On the live index that wording matched 10 of the 562 companies with no known stage. Test without monkeypatching: `test_avoided_stages_work_without_a_reviewed_company_tag`. Most jobs still have no known stage; the README says so.
- **Gap 2, degraded chat:** the notice is shown for a turn with `degraded=true`, with a unit test and an accessibility matrix state. A replayed turn does not carry the flag.
- **MEM-02:** production has 4 `memory_extract` tasks done and 4 successful model calls, no failures.
- **MEM-01:** no production chat has been long enough to need a summary. One real `conversation_summary` call on a local database with synthetic text succeeded and was stored.

**Deployed and checked at `bec980d`:** the live scenario run passed 10 of 10. For a disposable guest,
avoiding late and growth stages moved those companies off the first page, and clearing it restored
the order. "Early" itself was not checked on production; it uses the same path and is covered by the
test. The degraded chat notice was not induced on production; unit and browser tests cover it.
