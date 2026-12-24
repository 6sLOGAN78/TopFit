# Evidence for /about and /privacy

Where each statement on the two pages comes from. Checked on 2026-12-24 at `9378d17`; the account, memory and chat rows on the same day at the end of Phase 7. Paths under `services/`, `search/`, `llm/`, `agent/`, `worker/` and `api/` are in `backend/ranker/`.

- **Test** means `backend/tests/test_site_facts.py` fails when the code and `web/src/content/site-facts.json` disagree.
- **Code read** means nothing watches it. Check it again when that file changes.
- **Owner** means it cannot be read from the repository.

## What is stored, and for how long

| Claim | Where | Checked by |
|---|---|---|
| Every table with user data is listed | `services/erasure.py:12` `OWNED_TABLES` | Test, plus the schema inventory in `test_erase_guest.py` |
| No other table holds user data, except the three named as unowned | `backend/migrations/versions/` | Test: a new table fails until it is listed |
| Opening any page creates a guest | `web/src/app/providers.tsx:45`, `services/sessions.py:49` | Code read |
| An account adds the email address and an argon2id hash of the password | `0017_accounts.py`, `services/accounts.py` | Code read, and `test_accounts.py` |
| The email address is not verified and no email is sent. A forgotten password cannot be reset | No mail library or mail setting in the repository | Code read |
| Signing in moves the guest's data to the account; signing in or out replaces the session cookie | `services/accounts.py` `_merge`, `api/auth.py` | `test_accounts.py` |
| Sign-in attempts are counted per address and per email, both as keyed hashes | `search/ratelimit.py` `check_login_limit` | Code read |
| The resume file is read in memory and not stored. Its text is kept | `services/resume_files.py:35`, `services/profiles.py:93` | Code read, and `test_resume_files.py` |
| Profile, preferences, and the vectors made from the profile and from saves and skips | `0010_profiles.py`, `0015_feedback_vector.py` | Code read of the columns |
| Chat messages, titles and summaries | `0014_chat_memory.py`, `agent/context.py:251` | Code read of the columns |
| Memories. A deleted one leaves a key without its text. The message it came from stays | `services/memory.py` `delete_memory` | Code read |
| A replaced memory is kept, unused and not listed, until the newer one is deleted | `services/memory.py` `add_memory` | `test_memory_supersede.py` |
| A profile built in chat holds only what the user said there; a level can be estimated from the years | `agent/intent.py` `stated_profile`, `agent/tools.py` `_profile` | `test_chat_tools.py` |
| Saves, skips and their undo; opened jobs | `0012_feedback.py`, `services/interactions.py` `record` | Code read of the columns |
| Seen jobs: search, job, position, time | `0016_job_impressions.py` | Code read of the columns |
| Search words, filters and results, including searches that chat makes | `search/service.py:87`, `agent/tools.py` `_search` | Code read |
| Searches go after 90 days, or earlier for space but never in the first 7 | `worker/scheduler.py:37`, `services/log_budget.py:66` | Test |
| Seen jobs go with their search, opened jobs after 90 days | `0016_job_impressions.py` cascade, `worker/scheduler.py:146` | Test for the period, code read for the cascade |
| Finished tasks 30 days, counters 2 days | `worker/scheduler.py:36`, `:38` | Test |
| Model calls: purpose, model, tokens, cost, error type. No text | `0003_llm.py` | Code read of the columns |
| Data of guests who never return has no end date | `docs/operations/retention.md`, no deletion of `users` outside `erase` | Code read |

## Cookies and addresses

| Claim | Where | Checked by |
|---|---|---|
| `rk_session`, 30 days, not renewed | `services/sessions.py:14`, `api/auth.py` | Test |
| `rk_gid`, 30 days after the last search | `search/ratelimit.py:29`, `:105` | Test for the period |
| Both are HttpOnly and only for this site. No advertising or analytics script | `api/auth.py`, `web/src/proxy.ts` content policy (`connect-src 'self'`) | Code read |
| Theme and search model choice stay in the browser and survive deletion | `web/src/lib/theme.ts`, `web/src/lib/parse-model.ts` | Code read |
| The database holds an address only as a keyed hash, in counters | `search/ratelimit.py:92` | Code read |

## Server logs

| Claim | Where | Checked by |
|---|---|---|
| App logs hold the path, status and time, not the address, the search words or the text | `observability.py:230`, `:139` | Code read, and `test_logging_redaction.py` |
| Caddy keeps no log of normal requests | `deploy/Caddyfile` has no `log` for the site | Local run of `caddy:2.11.9-alpine`: a normal request left no line |
| When the app does not answer, Caddy logs the path, status and error, not the address, the query or any header | `deploy/Caddyfile` `log` filter | Local run of `caddy:2.11.9-alpine` with the app down, with search words in the link and in `Referer`: none were in the line |
| At most the newest 50 MB per service | `deploy/bootstrap.sh:115` | Test |

## Totals for the owner

| Claim | Where | Checked by |
|---|---|---|
| Service counters have no user, address or text in their labels | `metrics.py` | `test_metrics.py`: `test_no_label_says_who_did_what` |
| They are kept for 15 days | `deploy/compose.prod.yaml` `--storage.tsdb.retention.time` | Test |
| The owner's page shows totals only | `services/admin_stats.py` | Code read, and `test_admin_stats.py` |
| Only an account with the role `admin` can open it. The role is set on the server | `api/admin.py`, `cli.py` `users set-role` | `test_admin_stats.py` |

## Who else receives it

| Claim | Where | Checked by |
|---|---|---|
| The AI provider is OpenRouter, with Claude Sonnet 5.5 for chat and Claude Haiku 5.5 for small calls | `settings.py:26` defaults to Anthropic and also supports OpenRouter | **Owner: confirmed on production in Phase 5, recheck in 06-12** |
| The account's email address and password are never sent to a model | No `email` or `password_hash` in any query under `agent/`, `llm/`, `services/memory_extraction.py` or `services/profiles.py` | Code read |
| Every kind of model call about a user is listed with what it sends | `services/profiles.py:60`, `services/memory_extraction.py:124`, `agent/context.py:278`, `agent/loop.py:437`, `search/parse.py:758`, `services/rerank.py:94` | Test for the list, code read for what is sent |
| Search words can go to a model: what the rules could not place, plus numbers | `search/parse.py:629` `_fallback_input` | Code read |
| Resume, chat and search word calls ask OpenRouter for providers that do not collect prompts. Jev is called without that request | `llm/providers/openrouter.py:243`, `:369`, `search/parse.py` `private=` | Test |
| Answers about search words are cached under a hash, only for a search without a guest. "Delete all my data" leaves them | `search/parse.py:749`, `:772` | Code read |
| Jev is used only when it is offered and chosen | `settings.py:37`, `search/parse.py:740` | Code read |
| Model reranking is off, so profiles are not sent for scoring | `backend/config/ranking.yaml` `rerank.enabled` | Test |
| Sentry gets the error type, code position, page path, method, time and version. The browser's address is not forwarded | `observability.py:162`, `web/src/lib/monitoring.ts:65`, `web/src/app/monitoring/route.ts` | Code read, and `test_monitoring.py`, `monitoring.test.ts` |
| Azure, Central India, runs the server | `docs/decisions/0000-hosting-and-memory.md` | Owner: recheck in 06-12 |
| GitHub stores encrypted backups | `deploy/backup.sh`, `docs/runbook.md` | First backup made and restored on 2026-12-24. The nightly job is on since 2026-12-24 |
| UptimeRobot asks only for the health page. DuckDNS only resolves the name. Neither gets user data | `docs/operations/monitoring.md` | Code read |
| The meaning search runs on our server | `embeddings/embedder.py` (fastembed) | Code read |

## Deletion and backups

| Claim | Where | Checked by |
|---|---|---|
| "Delete all my data" removes every listed table at once | `services/erasure.py:46` | `test_erase_guest.py` |
| What stays: monthly cost without identity, address counters for up to 2 days, cached answers about search words | `services/erasure.py:34`, `:88` | Code read |
| Backups go within 31 days: 30, plus a day because pruning runs daily | `deploy/backup.sh:15`, `deploy/backup-repo/retention.yml:28` | Test |
| If backups stop, the newest is kept until the service is restored or shut down | `deploy/backup.sh:34`, `retention.yml:66`, `docs/runbook.md` | Test |
| A copy downloaded for a restore drill is deleted before its backup is 31 days old | `docs/runbook.md` "Restore drill" | Owner: a manual step |
| Restoring a backup brings back what was deleted since | `docs/runbook.md` "After any restore" | Code read |

## Jobs and ranking

| Claim | Where | Checked by |
|---|---|---|
| Sources, checks a day and closing rules | `backend/config/sources.yaml`, `backend/ranker/ingest/expiry.py` | Test |
| Internshala refuses our server, so there are no jobs from it | `docs/decisions/0001-sources.md`, recheck of 2026-12-11 | Owner: recheck in 06-12 with `ranker runs report`. If it works again, empty `blockedSources` |
| Hacker News: public posts, read by a model, kept as jobs. No user data is involved | `backend/ranker/ingest/hn_extract.py:313` | Test that the call has no user. Owner: `HN_ENABLED` is on in production since 2026-12-24 |
| Weights, RRF constant, pool, company limit, diversity, feedback vector | `backend/config/ranking.yaml` | Test |
| Diversity barely changed the results, and AI gave the grades | `docs/decisions/0007-diversity-and-feedback.md` | Code read |

## When a feature is switched on

Change the flag in `web/src/content/site-facts.json`, set `lastUpdated`, and **deploy before switching the feature on**, so that the pages never say less than the site does.

| Feature | Flag | Then |
|---|---|---|
| Backups | `features.backups` to `true` | Create `backup.env` and the daily job ([runbook](runbook.md#first-setup)). Update the GitHub row above |
| Hacker News | `features.hackerNews` to `true` | Set `HN_ENABLED=true` on the server. Update the Hacker News row above |
