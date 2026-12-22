# Monitoring runbook (OPS-05)

Errors go to Sentry; liveness is checked by an external uptime monitor on `/api/healthz`.
Nothing here is configured until the owner completes the 05-12 checkpoint. See "Setup status".

## Sentry

Three DSNs or projects: API, worker and web.

| Component | Where the DSN is set |
|-----------|----------------------|
| API and worker | `SENTRY_DSN` in the production `.env` on the VPS |
| Web | GitHub Actions secret `NEXT_PUBLIC_SENTRY_DSN`, used at web build time (see 05-15) |

With `SENTRY_DSN` empty the backend never initialises Sentry and starts normally.

Scrubbing guarantees (`ranker/observability.py`, `scrub_event`): `send_default_pii=False`, no local
variables, no request bodies, no breadcrumbs. Each event is rebuilt from an allow-list: exception type,
message (emails and key=value secrets masked, 200 characters max), frames (filename, function, line),
route template, request path and method, environment, release and the `component` tag. Cookies, headers,
query strings, user fields, prompts and resume text are never copied. Canary tests prove it
(`backend/tests/test_monitoring.py`).

### Send a synthetic error

Backend, from the VPS with the production environment loaded:

```bash
docker compose exec api uv run python -c "import sentry_sdk; from ranker.observability import init_sentry; from ranker.settings import get_settings; init_sentry(get_settings(), 'api'); sentry_sdk.capture_exception(RuntimeError('synthetic-sentry-check')); sentry_sdk.flush()"
```

Web: use the web test page from 05-15. Confirm the event shows in Sentry with no cookies, headers or body.

## Uptime

An external monitor (UptimeRobot or Better Stack free tier) checks `https://<PUBLIC_HOSTNAME>/api/healthz`
every 5 minutes and expects HTTP 200. It alerts after 2 consecutive failures. The alert contact is kept
private and outside git. `/api/healthz` touches neither the database nor the LLM, so an LLM outage or an
exhausted budget never turns it red; a red check means the API process or the proxy is down.

## Recovery

1. `docker compose ps` on the VPS; restart the failed service with `docker compose up -d <service>`.
2. `docker compose logs --tail=200 api` (logs are redacted JSON, request IDs included).
3. If the last deploy caused it, roll back by setting `IMAGE_TAG` to `PREVIOUS_IMAGE_TAG` and re-running
   `docker compose up -d`.
4. Check `/api/readyz` to separate a database or model problem from a proxy problem.
5. Look up the matching Sentry issue by release and `component` tag.

## Setup status

| Item | Status |
|------|--------|
| Sentry API/worker DSN | pending (owner, 05-12 checkpoint) |
| Sentry Web DSN | pending (owner, 05-12 checkpoint) |
| Uptime monitor on /api/healthz | pending (owner, 05-12 checkpoint) |
| Alert contact | pending (owner, 05-12 checkpoint) |
