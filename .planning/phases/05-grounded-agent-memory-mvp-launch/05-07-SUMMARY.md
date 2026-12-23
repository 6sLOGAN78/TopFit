---
phase: 05-grounded-agent-memory-mvp-launch
plan: "07"
subsystem: evals
tags: [eval, agent, grounding, injection, spend-cap, intent]
requires: ["05-05"]
provides:
  - "evals/agent_eval.py: load_scenarios, run_eval, EvalReport, live_settings, measure_intent"
  - "CLI: ranker eval agent, ranker eval agent-intent"
  - "evals/data: agent_scenarios.jsonl (10), agent_jobs.json, agent_intent.jsonl (60)"
  - "docs/evals/agent.md"
affects: [05-12, 05-16]
key-decisions:
  - "The eval makes its own Postgres container and marks it; a database without the mark is never emptied"
  - "The live cap is checked before every call against a byte-based worst case; unfinished calls keep it"
  - "Checks read database rows, tool calls and events, never the script"
  - "An unknown citation fails a scenario even when blocked, except in the two injection scenarios"
requirements-completed: []
completed: 2026-12-23
---

# Phase 5 Plan 07: Agent scenario eval Summary

Ten frozen scenarios run through the production turn loop. Offline replay passes 10 of 10. No
live call has been made, so EVAL-06 stays open until 05-12.

## Results

- Replay: 10/10, ungrounded delivered 0, injection 2/2, `launch_ready` false (replay never is).
- Full backend suite: 17 parts, all exit 0, 111 of 111 files.
- ruff check, ruff format --check, pyright, OpenAPI --check, `ranker eval agent --replay`: pass.
- Write-intent gate: preferences 5/31 false refusals, 10/37 false permissions; saves 10/22 and
  5/62. The lists are in docs/evals/agent.md. `intent.py` was not changed.

## Commits

- 4e8e9ba: labelled write-intent set, committed before the first measurement
- ff193c3: scenarios, fixtures and tests (written first; not run before the implementation)
- d6e6ee6: runner, CLI, judge, report

## Deviations from the plan

- Live mode follows `LLM_PROVIDER`: with `openrouter` it needs `OPENROUTER_API_KEY` and uses
  `OPENROUTER_AGENT_MODEL`; `ANTHROPIC_API_KEY` is required only for `anthropic`.
- `launch_ready` is stricter: also all ten scenarios passed, none aborted, no stand-in provider.
- Jobs are in a separate `evals/data/agent_jobs.json`; scenarios name a fixture in it.
- Added `--judge-model`, `ranker eval agent-intent`, and a `.gitignore` line for the report.
- The judge call is made with `private=True`, so free or retaining models are refused.
- The memory ranking is also checked with a fixed probe search, because a live model words
  its queries differently from turn to turn.
- Tasks 1 and 2 share one implementation commit.

## Findings

- "No fintech" does not change ranking for a user without an approved profile (checked by
  removing the profile from the memory scenario). Dislikes are applied only by the
  personalised ranker. A fresh guest in the 05-12 memory journey would see no change in
  results.
- The intent gate accepts current pay and monthly figures as annual floors, other people's
  wants, a past city, a write after "don't save this to my preferences", "No wait, don't",
  and saves the earlier cards on "find python jobs and save them all".

## Not proven

- Nothing ran against a real model: tool choice, filter extraction, faithfulness, latency and
  cost are unmeasured.
- The OpenRouter judge call (structured output, reasoning off) is untried on the agent model.
- A live model may pick memory wording the allowed lists do not include. Look at each such
  failure before changing a scenario, and record any change.

## For 05-12

1. Run from a dev checkout with Docker and dev dependencies, not from the production image.
2. Export the variables (the command reads no `.env`): `LLM_PROVIDER=openrouter`,
   `OPENROUTER_API_KEY`, `OPENROUTER_AGENT_MODEL`, and `LLM_MONTHLY_BUDGET_USD` at least the cap.
3. `cd backend && uv run ranker eval agent --live --max-usd 2 --out <report.json>`.
4. Record provider, `agent_model`, `judge_model`, spent_usd, faithfulness, first-token p95.
5. If the judge scores are missing, read `llm_errors` and retry with `--judge-model`.
6. The eval's cap cannot see production's spend this month; check that separately.

## Self-Check: PASSED

Key files and the three commits above exist.

## Follow-up by the orchestrator

The numbers above are the first measurement. Both findings were then fixed on this branch:

- `agent/intent.py`: unasked writes in the labelled set went from 15 to 0 and wrong refusals from 15 to 5. The set informed the fixes, so it is now a regression test, not an estimate; `docs/evals/agent.md` keeps both tables.
- `search/service.py`, `services/recommendations.py`: users without an approved profile now get avoided companies, industries and stages last.
