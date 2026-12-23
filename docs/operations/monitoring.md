# Monitoring runbook (OPS-05)

Errors go to Sentry; liveness is checked by an external uptime monitor on `/api/healthz`.
Nothing here is configured until the owner completes the 05-12 checkpoint. See "Setup status".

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
every 5 minutes and expects HTTP 200. It alerts after 2 consecutive failures. The alert contact is kept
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
| Sentry API/worker DSN | pending (owner, 05-12 checkpoint) |
| Sentry Web DSN | pending (owner, 05-12 checkpoint) |
| Uptime monitor on /api/healthz | pending (owner, 05-12 checkpoint) |
| Alert contact | pending (owner, 05-12 checkpoint) |
