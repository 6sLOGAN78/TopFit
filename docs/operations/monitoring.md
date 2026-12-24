# Monitoring runbook (OPS-05, OPS-11)

| Question | Where |
|---|---|
| Is the site up? | UptimeRobot, every 5 minutes, sends email |
| What went wrong in the code? | Sentry, sends email |
| How fast, how busy, how much memory and AI money? | Grafana at `https://<PUBLIC_HOSTNAME>/grafana/`, sends nothing |

Sentry and UptimeRobot have been active since 2026-12-23. See "Setup status".

## Grafana

Two dashboards: **TopFit service** and **TopFit AI and jobs**. They come from `deploy/monitoring/grafana/` and cannot be edited in the browser. History goes back 15 days. The reasons are in [ADR 0008](../decisions/0008-monitoring-and-measurement.md).

The user is `admin`. The first deploy made a random password. Read it on the server:

```bash
ssh deploy@<host> 'cut -d= -f2 /srv/ranker/grafana.env'
```

Set a new password on the server, in `/srv/ranker`. Grafana reads `grafana.env` only when it creates its database, so change both:

```bash
new=$(openssl rand -hex 24)
printf '%s' "$new" | docker compose -f compose.prod.yaml exec -T grafana grafana cli admin reset-admin-password --password-from-stdin
printf 'GF_SECURITY_ADMIN_PASSWORD=%s\n' "$new" > grafana.env
```

### Alerts

The panel "Alerts now" lists what is firing. Nothing sends these alerts.

| Alert | Meaning | What to do |
|---|---|---|
| `HighErrorRate` | Over 5% of requests failed for 10 minutes, with at least 10 requests | Open the newest issue in Sentry. If it began with a deploy, [go back](../runbook.md#a-new-version-is-broken) |
| `ApiDown` | The API did not answer for 3 minutes | See "Recovery" below |
| `WorkerDown` | The worker did not answer for 5 minutes, so nothing is imported | `docker compose -f compose.prod.yaml logs --tail=100 worker`, then `up -d worker` |
| `IngestStale` | A source had no good import for 36 hours | See [A job source is down](../runbook.md#a-job-source-is-down) |
| `HostMemoryLow` | Under 300 MB of memory was left for 10 minutes | Look at "Memory per container". If the site is slow, switch monitoring off |
| `LlmBudgetNearlySpent` | 90% of this month's AI budget is spent | Nothing breaks: at 100% chat stops and search goes on. Raise `LLM_MONTHLY_BUDGET_USD` or wait for the next month |

`hn` and `board_discovery` run weekly and are left out of `IngestStale`.

### Switch monitoring off

It uses up to 480 MB and the site does not need it:

```bash
docker compose -f compose.prod.yaml stop prometheus grafana node-exporter
```

The next deploy starts it again. To keep it off, also remove the three services from `compose.prod.yaml` in the repository.

### Something is missing in Grafana

- **No page at `/grafana/`:** `docker compose -f compose.prod.yaml logs --tail=50 grafana`. "grafana.env has no password" means that the file is missing. Run `deploy.sh` again.
- **"Memory per container" is a flat line:** `container-memory.sh` runs every minute from the crontab of `deploy`. Run it by hand to see the error.
- **A counter fell to zero:** normal after a deploy. Counters live in the memory of the process, and the graphs handle the restart.

## Sentry

Two DSNs: one shared by the API and the worker (told apart by the `component` tag), one for the web.

| Component | Where the DSN is set |
|-----------|----------------------|
| API and worker | `SENTRY_DSN` in the production `.env` on the VPS |
| Web | GitHub Actions secret `NEXT_PUBLIC_SENTRY_DSN`, used at web build time (see 05-15) |

With `SENTRY_DSN` empty the backend never initialises Sentry and starts normally.

Scrubbing guarantees (`ranker/observability.py`, `scrub_event`): `send_default_pii=False`, no local
variables, no request bodies, no breadcrumbs. Each event is rebuilt from an allow-list: exception type and module (never the message),
frames (filename, function, line),
route template, request path and method, environment, release and the `component` tag. Cookies, headers,
query strings, user fields, prompts and resume text are never copied. Canary tests prove it
(`backend/tests/test_monitoring.py`).

### Send a synthetic error

Backend, on the VPS, from the `deploy/` directory (the image has no `uv`; `python` is the app's venv):

```bash
docker compose -f compose.prod.yaml exec api python -c "import sentry_sdk; from ranker.observability import init_sentry; from ranker.settings import get_settings; print(init_sentry(get_settings(), 'api')); sentry_sdk.capture_exception(RuntimeError('synthetic-sentry-check')); sentry_sdk.flush()"
```

It prints `True` when a DSN is configured. The event shows type `RuntimeError` with no message text.
Also set `SENTRY_ENVIRONMENT=production` in that `.env`, since the default is `development`.

Web: open the deployed site, run `setTimeout(() => { throw new Error("sentry web test") })` in the
browser console and check for a `POST /monitoring`. The event shows type `Error` with no message text,
cookies, headers or body. The secret is read at image build time, so rebuild the web image after setting it.

## Uptime

An external monitor (UptimeRobot or Better Stack free tier) checks `https://<PUBLIC_HOSTNAME>/api/healthz`
every 5 minutes and expects HTTP 200. The free plan alerts on the first failure. The alert contact is kept
private and outside git. `/api/healthz` touches neither the database nor the LLM, so an LLM outage or an
exhausted budget never turns it red; a red check means the API process or the proxy is down.

## Recovery

Run these from the `deploy/` directory on the VPS.

1. `docker compose -f compose.prod.yaml ps`; restart the failed service with
   `docker compose -f compose.prod.yaml up -d <service>`.
2. `docker compose -f compose.prod.yaml logs --tail=200 api` (redacted JSON with request IDs).
3. If the last deploy caused it, roll back with `IMAGE_TAG=<PREVIOUS_IMAGE_TAG from .env> ./deploy.sh`.
4. Check `/api/readyz` to separate a database or model problem from a proxy problem.
5. Look up the matching Sentry issue by release and `component` tag.

## Setup status

| Item | Status |
|------|--------|
| Sentry API/worker DSN | active, test event received 2026-12-23 |
| Sentry Web DSN | active, test event received 2026-12-23 |
| Uptime monitor on /api/healthz | active (UptimeRobot, 5 minutes) |
| Alert contact | set, email |
