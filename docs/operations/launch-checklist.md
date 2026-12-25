# Launch checklist (owner)

Do these in order. First done on 2026-12-23 (see `docs/evals/mvp-launch.md`). Keys, DSNs and contact details go only where a
step says, never into git or a chat.

**Pushing to `main` deploys to production by itself.** Do not push until steps 1 to 6 are done.
A commit whose message contains `[verify-only]` is tested but not deployed.

## What this deploy changes

Production runs `37ce52a` (image tag `sha-37ce52a`). Compared with it:

- **Database**: no new migration. The chat and memory tables (`0014_chat_memory`) are already
  there.
- **Settings**: five new ones, all optional with defaults: `RATE_LIMIT_CHAT_GUEST_PER_DAY` (20),
  `RATE_LIMIT_CHAT_USER_PER_DAY` (100), `RATE_LIMIT_CHAT_IP_PER_DAY` (200),
  `CHAT_MAX_MESSAGE_CHARS` (2000), `CHAT_MAX_USER_MESSAGES` (50). Nothing missing from the server
  `.env` will stop startup.
- **Server files**: `compose.prod.yaml`, `Caddyfile` and `deploy.sh` are unchanged.
- **During the switch**: old API with the same database keeps working. The old web page keeps
  working against the new API. For a few seconds while containers are replaced requests can
  fail, and if the new web container is up before the new API, the chat page errors.
- **What becomes public**: the chat page, the profile page and `POST /api/chat`. Anyone can then
  spend LLM money, limited by the daily limits above and, in total, only by
  `LLM_MONTHLY_BUDGET_USD`.

## Steps

1. **Check the deploy is wired.** In a terminal in the repository run `gh secret list` and
   `gh variable list`. You need the secrets `DEPLOY_SSH_KEY`, `DEPLOY_HOST`, `EVAL_DATA_TOKEN` and
   the variables `PUBLIC_HOSTNAME`, `EVAL_DATA_REPO`. Without the first two or `PUBLIC_HOSTNAME`
   the deploy is skipped. Without the two eval ones no image is pushed and nothing deploys. In
   both cases the CI run can still look green.

2. **Write down the version you can go back to.** On the server:
   `cd /srv/ranker && grep -E '^(IMAGE_TAG|PREVIOUS_IMAGE_TAG)=' .env`. Expect `IMAGE_TAG=sha-37ce52a`.
   Keep this on paper: running the same deploy twice overwrites `PREVIOUS_IMAGE_TAG` with the new tag.

3. **Sentry.** Create a Sentry project for the backend and one for the web.
   The API and the worker share one DSN (one `SENTRY_DSN` in the one `.env` both read), and are
   told apart by the `component` tag.

   On the server, add to `/srv/ranker/.env`:

   ```
   SENTRY_DSN=<backend project DSN>
   SENTRY_ENVIRONMENT=production
   ```

   On your computer, set the web DSN (the command asks for the value):

   ```
   gh secret set NEXT_PUBLIC_SENTRY_DSN
   ```

   It is built into the web image, so it must be set **before** the push. If you set it later,
   rebuild by re-running the last CI run on `main`: `gh run list --branch main --workflow ci`, then
   `gh run rerun <run id>`. `SENTRY_ENVIRONMENT` applies to the API and worker only.

4. **LLM settings and spending limit.** In `/srv/ranker/.env` check:

   ```
   LLM_PROVIDER=openrouter
   OPENROUTER_API_KEY=<already set>
   OPENROUTER_MODEL=anthropic/claude-haiku-5.5
   OPENROUTER_AGENT_MODEL=anthropic/claude-sonnet-5.5
   LLM_MONTHLY_BUDGET_USD=<see below>
   ```

   `OPENROUTER_AGENT_MODEL` may be left out; that value is the default. A model missing from
   `backend/config/llm_prices.yaml` makes chat refuse to answer.

   Choose the **ceiling for this run** (suggested: $2.50 in total: cache probe $0.05, eval and
   judge $2.00, smoke and memory journey $0.45). Then set `LLM_MONTHLY_BUDGET_USD` to at least
   this month's spend so far plus $2.00, more if you expect visitors. The query for the spend so
   far is in `docs/evals/mvp-launch.md` under "Spend". At the limit, chat stops and search still
   works. Also check that the OpenRouter key has enough credit, and consider giving it a credit
   limit on OpenRouter as a second stop.

   Apply the `.env` changes (`restart` would not re-read the file):

   ```
   cd /srv/ranker && docker compose -f compose.prod.yaml up -d api worker
   ```

5. **Key for the two live runs on the development machine.** The cache probe and the agent eval
   run from a checkout, not on the server. Either run those two commands yourself
   (`docs/evals/mvp-launch.md`, commands 2 and 3), or export `OPENROUTER_API_KEY` in the shell
   the assistant uses. A separate key with its own credit limit makes the spend easy to read.

6. **Uptime monitor.** In UptimeRobot or Better Stack, monitor
   `https://topfit.duckdns.org/api/healthz` every 5 minutes, alert after 2 failures, to a private
   contact. It must send **GET**: this address answers `HEAD` with 405. In UptimeRobot, a keyword
   monitor looking for `ok` sends GET.

7. **Approve.** Get the commit to deploy with `git rev-parse main`, then reply:
   `approved: sentry-backend, sentry-web, uptime, spend $X.XX, deploy <sha>`.

8. **Deploy** by pushing `main`. Watch `gh run watch`; the `deploy` job must run, not be skipped.
   This is the first CI run of the browser accessibility step and of this code, so a failure
   before `deploy` is possible; production then stays as it is.

## Check first after deploying

1. On the server: `cd /srv/ranker && docker compose -f compose.prod.yaml ps` (all healthy, `worker`
   not restarting) and `grep ^IMAGE_TAG= .env` (`sha-` plus the first 7 characters of the SHA).
2. `make smoke PUBLIC_HOSTNAME=topfit.duckdns.org` from the repository.
3. `docker compose -f compose.prod.yaml logs --tail=200 api worker` for `llm_unknown_model_price`,
   `gateway_init_failed`, `llm_budget_exceeded` or repeated errors.
4. Open `/chat`, send one message, and see that the reply appears piece by piece.
5. Send the synthetic errors in `monitoring.md` and see both arrive in Sentry.

## Rolling back a bad deploy

If a new version does not start within 4 minutes, `deploy.sh` starts the one before it by itself
and the CI job fails. `.env` then names the old version, and there is nothing to roll back.

If the new version runs but is wrong, or the smoke test fails, go back by hand on the server, with
the tag of the last good release (`grep ^PREVIOUS_IMAGE_TAG= .env`; for the release after Phase 8 it is
`sha-0b2705b`, the Phase 8 release):

```
cd /srv/ranker && SKIP_MIGRATE=1 IMAGE_TAG=sha-0b2705b ./deploy.sh
```

To go back to before Phase 8, use `sha-f200a3a`.

This replaces the API, worker and web together. **Migrations are not rolled back** by any script,
and an old image stops at a migration it does not know, which is why `SKIP_MIGRATE=1` is needed.
Phase 8 adds migration 0018 (`users.role`). It has a default, so the older code works with it.

Phase 8 also adds three services (Prometheus, Grafana, node-exporter), one crontab line for
`container-memory.sh`, and `grafana.env` with a random password. They can stay after a rollback.
To stop only them: `docker compose -f compose.prod.yaml stop prometheus grafana node-exporter`.

Do not deploy between 03:30 and 07:30 or 15:30 and 17:00 IST, when imports and their clean-up run.

The next push to `main` deploys again, so revert the bad commit before pushing anything else.

To only stop LLM spending without rolling back, set `LLM_MONTHLY_BUDGET_USD=0` and run
`docker compose -f compose.prod.yaml up -d api worker`.
