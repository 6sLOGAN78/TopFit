---
phase: 05-grounded-agent-memory-mvp-launch
plan: "06"
subsystem: api
tags: [sse, chat, rate-limit, openapi, disconnect]
requires: ["05-05", "05-09"]
provides:
  - "POST /api/chat: one agent turn as native SSE"
  - "search/ratelimit.py: check_chat_limit (daily account and IP buckets)"
  - "agent/loop.py: replay_turn(engine, owner, conversation_id, turn_key)"
  - "OpenAPI/SDK types TokenPayload, ToolStatusPayload, JobsPayload, DonePayload, ErrorPayload, ChatRequest"
  - "deploy/smoke-chat.py"
affects: [05-08, 05-12]
key-decisions:
  - "A refused or replayed message uses no chat allowance; a turn refused as busy by run_turn does"
  - "The 50-message cap is checked before the stream and again when the turn is claimed"
  - "The turn iterator is closed by a dependency teardown, not left to cancellation or the garbage collector"
completed: 2026-12-23
---

# Phase 5 Plan 06: Chat over SSE Summary

`POST /api/chat` streams one agent turn as `token`, `tool_status`, `jobs` and then exactly one `done` or `error`. Every refusal is a normal JSON error before anything is stored, reserved or sent to a provider.

## Commits

- 80e2448: failing tests (endpoint, limits, delivery)
- ea77b75: endpoint, limits, replay, OpenAPI
- cc9f43f: web SDK, contract test, public probe

## Behaviour

- **Order of checks:** origin/CSRF/session (403), body (422), conversation owned (404), replay lookup, message cap (409), chat limit (429). A foreign and a missing conversation give the same 404.
- **Limits:** per UTC day, 20 per guest, 100 per signed-in user, 200 per hashed IP. Both buckets are counted in one transaction, so a refused request counts in neither. Concurrent requests queue on the counter row. Search limits are unchanged.
- **What counts:** every turn that passes the checks, including one that then ends in `llm_unavailable`, a busy conversation or the claim-time cap. 403, 404, 409, 422, 429, replays and the no-gateway error do not.
- **Replay:** a repeated `turn_key` is answered by `replay_turn`, which only reads, so it needs no limit and works in a full conversation or with the allowance used up.
- **Connections:** none is held while the response streams (checked-out count is 0 while a scripted provider is paused).
- **Keep-alive:** FastAPI's native SSE reads the generator in its own task and inserts `: ping` after 15 idle seconds, so a slow model or tool is not cancelled.
- **Disconnect:** the reply is stored once as `interrupted`, the lease released and the spend row settled. Without the teardown close, a turn parked between two events was left to the garbage collector and failed to store; a test covers this.

## Deviations

- **`agent/loop.py` changed** (not in the plan's file list): `replay_turn`; the replay lookup is now one statement (it could report a turn that had just finished as interrupted); the claim re-checks the message cap under the owner lock and yields `Error("conversation_full")`, a new error code.
- **Account deletion** now removes the `chat:g:` and `chat:u:` counters (`services/erasure.py`).
- **`ApiError`** added to `api/errors.py` for the `conversation_full` code.
- **Blank, NUL-only and unencodable messages** are refused with 422; before, they would have failed inside the turn.
- **`CHAT_MAX_MESSAGE_CHARS`** can only lower the 2,000 limit, which is fixed in the request schema.
- **Probe:** there is no `/api/session`; it bootstraps through `/api/auth/guest`. It also fails on an `error` event or a reply with no token.
- **`.env.example`** uses upper-case names, so the plan's lower-case `grep` for `rate_limit_chat_guest_per_day` finds nothing; `test_env_example.py` passes.

## For 05-08

- Request: `{message, conversation_id?, turn_key}` with `X-CSRF-Token` and cookies. A new UUID per message; the same UUID when retrying that send.
- Before the stream: JSON error envelope. 403 `forbidden` (bootstrap the session again), 404 `not_found`, 409 `conversation_full`, 422 `validation_error`, 429 `rate_limited` with `Retry-After` in seconds (up to a day).
- Stream: append `token.text`; `jobs` comes at most once, just before the terminal event; text holds `[[job:ID]]` markers. Lines starting with `:` are pings. `jobs` and `tool_status` may be absent.
- `error.code`: `llm_unavailable` (reply stored as interrupted; retry with a new key), `rate_limited` (a reply is still being written and nothing was stored; wait, then retry with the same key), `internal` (failed, or replay of an interrupted reply; retry with a new key), `conversation_full` (rare race).
- Stream ends with no terminal event: retry with the same key. It replays, or answers `rate_limited` while the turn is still being stored.
- A replay has no `tool_status`, sends the whole text as one `token`, and always says `degraded: false`.
- `conversation_id` arrives only in `done`. If a first turn fails, find the conversation through `GET /api/conversations`, or the next message starts a new one.
- Do not use the generated `chatApiChatPost` with its defaults: that SSE client retries non-2xx responses with no attempt limit, drops the error body and yields data without the event name. Use `fetch` with an SSE parser and the generated types and zod schemas.

## Checks

At cc9f43f: full backend suite passes (112 of 112 files, all 17 exit codes 0); ruff check, ruff format, pyright and OpenAPI `--check` clean; `gen:api` leaves no diff; vitest 72 passed; typecheck and lint clean.

## Not proven

- Nothing ran against a live model or a deployed host. `deploy/smoke-chat.py` was tested offline only; its first real run is 05-12's.
- Unbuffered delivery through Caddy and any CDN is not tested; the HTTP tests talk to uvicorn directly.
- Sessions are guest-only today, so the 100/day limit is tested by calling `check_chat_limit`, not through the endpoint.
- Prompt disconnect detection relies on uvicorn reporting ASGI spec 2.3. The disconnect tests would show a change.
- `npm run build` and the CI Schemathesis job were not run.

## Self-Check: PASSED
