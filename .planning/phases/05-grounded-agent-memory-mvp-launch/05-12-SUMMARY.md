---
phase: 05-grounded-agent-memory-mvp-launch
plan: "12"
subsystem: ops
status: "complete"
tags: [launch, evidence, smoke, rollback]
requires: ["05-07", "05-14", "05-15"]
provides:
  - "backend/tests/test_mvp_launch.py: check_evidence for docs/evals/mvp-launch.md"
  - "deploy/smoke-chat.py --memory-journey and --dry-run"
  - "docs/evals/mvp-launch.md: evidence template and live commands"
  - "docs/operations/launch-checklist.md: owner steps for Task 2"
requirements-completed: []
---

# Phase 5 Plan 12: Launch rehearsal and live evidence

**Complete on 2026-12-23.** Tasks 2 and 3 are summarised here; everything below "Task 1" is the
rehearsal as written before the live run, kept as history.

- **Owner setup:** Sentry (backend and web), an UptimeRobot monitor, and approval in chat:
  "approved: spend $2.50, deploy 8b7a2ec". The owner approved each later deploy with "Yes, fix and
  redeploy" and "Fix and redeploy".
- **Live runs:** three, one per deployed version: 9/10 at `8b7a2ec`, 8/10 at `6b4d474`, 10/10 at
  `f452e9f`. The launch gate is met at `f452e9f`. USD 0.4873 spent of the 2.50 ceiling.
- **Fixed on the way:** the judge call (finding 2 below), industry preferences beyond Stripe and
  Ramp (finding 1), the job-id wording, saved filters that could not be dropped in chat, and the
  refusal that led to a question.
- **Missed target:** first token p95 4843 ms against 2500 ms in the eval.
- **Open:** the synthetic events of the second and third runs were accepted but not looked up in
  Sentry; the owner checks that in 05-16. The job-details scenario scored 2 of 5 for faithfulness.

Numbers and causes: `docs/evals/mvp-launch.md`.

## Task 1: rehearsal

At this point Task 2 (owner setup and
approvals) and Task 3 (live run) were not started. No live host was contacted, no paid call was
made, no `.env` was read and nothing was pushed.

## Commits

- b369a87: evidence checker and journey tests
- 25dc682: memory journey, evidence template
- eddab5a: lint fix in the stand-in model
- 7ec76b5: owner launch checklist

## Rehearsal results

Run on 2026-12-23 at 7ec76b5 or the commit before it (only documentation was added between).

| Check | Exit |
|---|---|
| Backend suite (`suite.sh`, 17 parts, 115 of 115 files) | all 0 |
| `tests/test_smoke_chat.py`, `test_mvp_launch.py` after the lint fix | 0 (67 passed, 1 skipped) |
| `ruff check`, `ruff format --check`, `pyright` | 0 |
| OpenAPI `--check` | 0 |
| `ranker eval agent --replay` | 0 (10/10) |
| `make lint`, `make typecheck`, `make web-check` | 0 |
| web vitest | 0 (257 passed) |
| web `format:check`, `gen:api` without diff | 0 |
| `make web-a11y` | 0 (264 passed) |
| `docker build backend`, `docker build web` | 0 |
| API image `ranker.selfcheck` with no network | 0 |
| Web image: `/`, `/chat`, `/profile` | 200 |
| Web image: Playwright, axe, e2e or spec files | none found |

`make test` was not run as written (the suite is not run serially here). The suite ran before
the two-line lint fix in one test file, which was re-run on its own. Local Node is 22, while
`.nvmrc` says 24.24.0; the image build used 24.24.0. The containers and images made for the
rehearsal were removed.

## Live commands against the code (Task 3)

- **Cache probe does not work as the plan writes it.** `uv run pytest -m llm
  tests/test_agent_gateway_live.py` fails with a `database_url` validation error unless
  `DATABASE_URL` is set, and prints no token counts when it passes. The test file is outside
  this task. `mvp-launch.md` gives a replacement that calls the same probe and prints tokens and
  cost; it was run against a local stub.
- **Agent eval** works from `backend/` with `LLM_PROVIDER=openrouter`, `OPENROUTER_API_KEY` and
  `OPENROUTER_AGENT_MODEL` (checked up to the missing-key exit). It reads no `.env`.
- **Spend.** Neither run writes to a lasting database: the eval uses a throwaway one and the probe
  records nothing. A sum of production `llm_calls` also undercounts, because deleting the journey's
  guest moves its rows to `llm_monthly_spend`. `mvp-launch.md` adds three parts: the change in
  the production month total, the probe's line and the eval report's `spent_usd`.
- `python` in the plan is `python3` on this machine. The script was also run under Python 3.10.
- `make smoke` was not run (it needs the live host). `make deploy` ends by running it, so it
  needs `PUBLIC_HOSTNAME` too.
- The evidence commit after the live run needs `[verify-only]` in its message, or pushing it
  deploys a different SHA from the one the evidence names.

## Deploy safety from 37ce52a

No new migration (0014 is already in 37ce52a). Five new chat settings, all with defaults.
Compose, Caddyfile and `deploy.sh` unchanged. Old API and old web stay compatible; a few seconds
of errors are possible during the switch. The deploy makes the chat page and `POST /api/chat`
public for the first time. Rollback is `IMAGE_TAG=sha-37ce52a ./deploy.sh`. Migrations are never
rolled back automatically. Details are in the checklist.

## Findings not fixed (outside this task)

1. **"No fintech jobs" only affects Stripe and Ramp.** Ranking reads
   `config/company_tags.yaml`; Razorpay, PhonePe, Paytm and the other fintech companies in
   `industries.yaml` are not ranked down. A real user would see the memory as ignored.
2. **The judge call is untried.** `OpenRouterProvider.parse` sends `reasoning: {enabled: false}`,
   and Sonnet 5.5 is documented to reject disabled thinking. If it is rejected, the eval pays for
   all ten scenarios and returns no judge scores, and a second run costs again.
3. `monitoring.md` says three Sentry DSNs; API and worker share one. Its web test needs a browser.
4. `/api/healthz` answers `HEAD` with 405, so the uptime monitor must use GET.

## Deviations

- `backend/tests/test_smoke_chat.py` changed too (the journey tests live with the script's tests).
- One journey test runs the script against the real app on localhost with a stand-in model, in
  addition to the local stub server. It contacts nothing else.
- The script no longer follows redirects, for both probes.
- The journey also deletes any other memory its two turns made before comparing preferences.
- The evidence table has a `url` column and two extra rows (`provider_models`,
  `spend_ceiling_usd`).
- The checker requires 10/10 scenarios, as the eval's launch gate does. A live 9/10 leaves the
  Task 3 check failing; that is the owner's decision to make, not a reason to re-run.
- `docs/operations/launch-checklist.md` is new (asked for in the task).
- TDD: tests were written first and committed first, but were not run to fail before the code.

## Not proven

- Nothing about live behaviour: the model calling `update_preferences`, the worker extracting
  the memory within 60 s, cache reads over OpenRouter (upstream routing is not pinned), latency,
  faithfulness, cost.
- Whether production has an open Stripe or Ramp job. If not, the journey fails at its search
  step, before any paid call.
- The journey proves the change in search order and its reversal for that guest. It does not
  compare chat B's wording or cards, so "results change in chat B" rests on chat and the public
  search using the same search code.
- The plain probe still leaves its disposable guest on the server.
- CI has not run this code, including the browser accessibility step.
- Cost of the run: no measurement exists. The $2.50 ceiling is the plan's suggestion.

## Self-Check: PASSED

The four new files exist and the four commits are in `git log`.
