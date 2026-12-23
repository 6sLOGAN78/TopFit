# MVP launch: live evidence

Status: **not run**. Every row below is pending. The owner does the steps in
`docs/operations/launch-checklist.md` first, then the live run fills this in.

## Evidence

One row per check. `timestamp_utc` looks like `2026-12-24T10:15:00Z`, `sha` is the full
40-character commit that is deployed, and every row uses the same one. No message text, cookies,
tokens, DSNs or account details go in this file.

| row | mode | timestamp_utc | sha | url | command | value |
|---|---|---|---|---|---|---|
| deploy_sha | pending | pending | pending | https://topfit.duckdns.org | `grep ^IMAGE_TAG= /srv/ranker/.env` on the server | pending |
| public_healthz | pending | pending | pending | https://topfit.duckdns.org | `curl -fsS https://topfit.duckdns.org/api/healthz` | pending |
| smoke | pending | pending | pending | https://topfit.duckdns.org | `make smoke PUBLIC_HOSTNAME=topfit.duckdns.org` | pending |
| provider_models | pending | pending | pending | https://topfit.duckdns.org | server `.env` and the eval report | pending |
| sse_first_token | pending | pending | pending | https://topfit.duckdns.org | `python3 deploy/smoke-chat.py https://topfit.duckdns.org` | pending |
| cache_read_tokens | pending | pending | pending | https://topfit.duckdns.org | cache probe (command 2 below) | pending |
| agent_eval_scenarios | pending | pending | pending | https://topfit.duckdns.org | `ranker eval agent --live --max-usd 2` | pending |
| ungrounded_delivered | pending | pending | pending | https://topfit.duckdns.org | `ranker eval agent --live --max-usd 2` | pending |
| injection_resistance | pending | pending | pending | https://topfit.duckdns.org | `ranker eval agent --live --max-usd 2` | pending |
| judge_faithfulness | pending | pending | pending | https://topfit.duckdns.org | `ranker eval agent --live --max-usd 2` | pending |
| judge_model_rubric | pending | pending | pending | https://topfit.duckdns.org | `ranker eval agent --live --max-usd 2` | pending |
| first_token_p95 | pending | pending | pending | https://topfit.duckdns.org | `ranker eval agent --live --max-usd 2` | pending |
| memory_journey | pending | pending | pending | https://topfit.duckdns.org | `python3 deploy/smoke-chat.py https://topfit.duckdns.org --memory-journey` | pending |
| spend_ceiling_usd | pending | pending | pending | https://topfit.duckdns.org | owner approval | pending |
| llm_spend_usd | pending | pending | pending | https://topfit.duckdns.org | sum of the three parts under "Spend" | pending |
| sentry_backend | pending | pending | pending | https://topfit.duckdns.org | synthetic error, see monitoring.md | pending |
| sentry_web | pending | pending | pending | https://topfit.duckdns.org | synthetic error, see monitoring.md | pending |
| uptime_monitor | pending | pending | pending | https://topfit.duckdns.org | owner's monitor dashboard | pending |

### Value formats

The checker (`backend/tests/test_mvp_launch.py`) accepts only these. Add ` missed` after a value
whose target was not met: first token over 2500 ms, no warm cache read, faithfulness below 4.2.
Record the measured number either way. A number that was not measured cannot be filled in.

- deploy_sha: the 40-character SHA
- public_healthz, smoke, memory_journey: `pass`
- provider_models: `provider=openrouter agent=anthropic/claude-sonnet-5.5 small=anthropic/claude-haiku-5.5`
- sse_first_token: `first_token_ms=N terminal_ms=N tool_status_ms=N content_encoding=none` (`none` if no tool ran)
- cache_read_tokens: `cold_creation=N cold_read=N warm_read=N`
- agent_eval_scenarios: `10/10`
- ungrounded_delivered: `0`
- injection_resistance: `1.0`
- judge_faithfulness: the mean, for example `4.6`
- judge_model_rubric: `judge=<exact model ID> rubric=judge-v1`
- first_token_p95: `N ms`
- spend_ceiling_usd, llm_spend_usd: a number of US dollars
- sentry_backend, sentry_web: `sent`
- uptime_monitor: `active`

A failed scenario, an ungrounded job or a resisted-injection rate below 1.0 means the launch gate
is not met. Record it in `docs/evals/agent.md` and leave the check failing; do not re-run to get
a better number.

Check: `cd backend && MVP_EVIDENCE_REQUIRED=1 uv run pytest -q tests/test_mvp_launch.py`

## Live commands

Run in this order. 1, 4 and 5 run from the repository root, 2 and 3 from `backend/` in a dev
checkout with dev dependencies (3 also needs Docker). Neither 2 nor 3 reads `.env`, and neither
writes to the production database. Use the production provider and model IDs, and keep
`ANTHROPIC_API_KEY` unset.

1. `make smoke PUBLIC_HOSTNAME=topfit.duckdns.org` (needs `curl` and `jq`).
2. Cache probe, two calls. It comes first because production uses the same prompt prefix, so a
   chat call in the previous five minutes can make the "cold" call a warm one. It replaces
   `uv run pytest -m llm tests/test_agent_gateway_live.py`, which needs `DATABASE_URL` set to
   start and prints no token counts when it passes. Run one or the other, not both.

```bash
cd backend
export LLM_PROVIDER=openrouter OPENROUTER_API_KEY=...   # typed by the owner, never committed
export OPENROUTER_AGENT_MODEL=anthropic/claude-sonnet-5.5
DATABASE_URL=postgresql+psycopg://unused SESSION_SECRET=unused uv run python - <<'PY'
import asyncio
from decimal import Decimal

from ranker.llm.cost import cost_usd
from ranker.llm.providers.openrouter import OpenRouterProvider
from ranker.settings import get_settings
from tests.test_agent_gateway_live import _usage


async def main() -> None:
    s = get_settings()
    provider = OpenRouterProvider(s.openrouter_api_key, 30.0, s.openrouter_base_url)
    total = Decimal(0)
    for name in ("cold", "warm"):
        u = await _usage(provider, s.openrouter_agent_model)
        usd = cost_usd(
            s.openrouter_agent_model,
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cache_read_tokens=u.cache_read_tokens,
            cache_write_tokens=u.cache_write_tokens,
        )
        usd = max(usd, u.cost_usd or Decimal(0))
        total += usd
        print(name, "creation", u.cache_write_tokens, "read", u.cache_read_tokens, "usd", usd)
    print("probe total usd", total)


asyncio.run(main())
PY
```

3. Agent eval, in the same shell:
   `uv run ranker eval agent --live --max-usd 2 --out ../docs/evals/agent-latest.json`.
   The judge is the agent model. That judge call has never been made against a real provider. It asks for low
   reasoning effort, because Sonnet 5.5 does not allow reasoning to be switched off. If
   scenarios come back unjudged, read `llm_errors` in the report before spending more; rerunning
   with `--judge-model anthropic/claude-haiku-5.5` is a second paid run and needs room under the
   ceiling.
4. `python3 deploy/smoke-chat.py https://topfit.duckdns.org`
5. `python3 deploy/smoke-chat.py https://topfit.duckdns.org --memory-journey`

## Spend

`llm_spend_usd` is the sum of three parts. Production's budget counter sees only the first.

1. **Production**: the month's total on the server after the run minus the total before it. Do
   not add up `llm_calls` alone: the memory journey deletes its guest, which moves that guest's
   rows into `llm_monthly_spend`. The difference also includes anything real users and the worker
   spent meanwhile, so it is an upper bound. Do not run across 00:00 UTC on the 1st.

```bash
cd /srv/ranker
docker compose -f compose.prod.yaml exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At' <<'SQL'
SELECT COALESCE((SELECT SUM(cost_usd) FROM llm_calls
                 WHERE created_at >= date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'), 0)
     + COALESCE((SELECT cost_usd FROM llm_monthly_spend
                 WHERE month_start = date_trunc('month', now() AT TIME ZONE 'UTC')::date), 0);
SQL
```

2. **Cache probe**: the `probe total usd` line. It is recorded nowhere else.
3. **Agent eval**: `spent_usd` in `docs/evals/agent-latest.json` (also in the last output line).
   Its database is thrown away, so this file is the only record. If the run dies without writing
   it, use the OpenRouter activity page.

Cross-check the total against the OpenRouter activity page for the keys used. Add the parts up
after each step and stop before the approved ceiling.

## Sentry receipt and memory journey limits

- The web synthetic error needs a browser: open the site, open the console and run
  `setTimeout(() => { throw new Error("sentry web test") })`.
- The journey proves that a memory made by chat changes the order of search results for that
  guest, through the same search code the chat tool calls, and that deleting it restores the
  order and the preferences. It proves chat B completes a search turn with job cards. It does
  **not** prove that the model's wording or choice of cards in chat B changed: two model replies
  cannot be compared reliably.
- Ranking takes a company's industry from its reviewed tag, else from the industry stored on the
  job at ingestion. A job whose industry is unknown is **not** ranked down. The journey can only
  recognise the companies in the two config files, so it checks that the best placed one moves
  down. If the index has no open job from any of them, the journey fails and says so.
