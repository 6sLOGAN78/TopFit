---
phase: 05-grounded-agent-memory-mvp-launch
plan: "08"
subsystem: web
tags: [chat, sse, accessibility, retry]
requires: ["05-06", "05-15"]
provides:
  - "/chat page: transcript, composer, verified job cards, conversation picker"
  - "web/src/lib/chat-stream.ts: streamChat, abortAllChats, resolveMarkers"
  - "Header links Chat and Profile, behind a Menu button below 640px"
  - "JobCard headingId prop"
affects: [05-10, 05-14]
tech-stack:
  added: ["eventsource-parser ~4.1.3"]
key-files:
  created:
    - web/src/app/chat/page.tsx
    - web/src/components/chat/use-chat.ts
    - web/src/components/chat/transcript.tsx
    - web/src/components/chat/composer.tsx
    - web/src/components/chat/chat-jobs.tsx
    - web/src/components/chat/chat.test.tsx
    - web/src/lib/chat-stream.ts
    - web/src/lib/chat-stream.test.ts
  modified:
    - web/src/components/search/site-header.tsx
    - web/src/components/search/job-card.tsx
    - web/package.json
    - web/package-lock.json
key-decisions:
  - "Try again reuses the turn_key only when the turn may have run; it is always a click"
  - "An unfinished reply shows no part of a marker; a finished or reloaded one shows an unknown marker as text"
  - "A failed first turn's conversation is matched by being new and holding exactly that one message"
completed: 2026-12-23
---

# Phase 5 Plan 08: Chat Page Summary

`/chat` streams a turn over `fetch` with `eventsource-parser`, shows tool status and verified job cards with Save, Skip and Open, reloads stored conversations, and handles interruption, unavailability and refusals.

## Commits

- 2f63bda: failing stream-reader tests, dependency
- 20429c9: stream reader and marker resolver
- 5531469: chat page, components, header nav

Task 2 has one commit; its tests were written before the run that verified them but not committed separately.

## Retry and ownership rules

| Ending | Try again sends |
|---|---|
| Stream ends with no terminal event, network error, 5xx | same turn_key |
| `error rate_limited` | same turn_key |
| Stop, `error internal`, `error llm_unavailable` | new turn_key |
| 429, 409, 422, 404 before the stream | no button; the message goes back into the composer |

- A 401 or 403 before the stream renews the session and resends once with the same key. An existing conversation is not resent under a different owner; the old owner's chat is cleared.
- Before a new-key send with no conversation ID, the page looks for the conversation the failed turn created: not in the list taken before that send, with exactly one user message equal to the one sent. None or several means a new conversation. If the lookup request fails, nothing is sent.

## Deviations from plan

- **Retry keys** replace T-05-08-04's "always a new turn_key", as the orchestrator instructed.
- **Extra files:** `use-chat.ts` (state), `chat-jobs.tsx` (cards with Save and Skip, which live inline in the feed and could not be reused), `job-card.tsx` (`headingId`, so references can focus a card heading).
- **TextDecoder:** `stream: true` is passed to `decode`, not to the constructor as the plan wrote.
- **Copy not in the UI-SPEC** (it has none for these states): "Your session changed. Send your message again.", "Conversation not found.", "Please shorten or rephrase your message.", "Couldn’t load this chat", "Couldn’t load your chats", "Loading chat…", "Current chat", "Untitled chat", "Menu", "Job saved.", "Job skipped.". Internal, busy and replay errors show the server's fixed message.
- **Header** collapses at a fixed breakpoint (below 640px), not by measuring wrapping.
- **No automatic scrolling** of the transcript.
- **Node engine:** eventsource-parser 4.1.3 declares Node >= 22.12; `package.json` still says >= 20.9. CI and Docker use 24.24.0.

## Checks

At 5531469, in `web/`: vitest 113 passed (11 files); typecheck clean; `eslint --max-warnings 0` clean; `prettier --check` clean; `npm run build` succeeds; `npm ci` from the lockfile exits 0. `git diff` against the base touches nothing in `backend/`, so the backend suite was not run.

A throwaway script drove the production build in Google Chrome with a mocked API at 360, 768 and 1280px: no horizontal overflow (menu open or closed), two panes only at 1280, references and "View jobs" move focus, no partial marker visible, message text not in the URL. The only failed request was the `/profile` prefetch (404 until 05-10). The script is not committed.

## For 05-10

- `chat-stream.ts` and the chat page listen for `rk:private-data-cleared`; nothing dispatches it yet.
- Query keys: `["private","conversations",owner]`, `["private","jobs",owner,"feed"|"saved"]`, `["private","session"]`. Conversation details are not cached. The 05-10 plan's `["conversations"]` key would match nothing.
- The header already links `/profile`.

## For 05-14

- Names: textbox "What kind of job are you looking for?", combobox "Conversation", buttons "New chat", "Send", "Stop", "Try again", "Menu", list "Messages", heading "Jobs from this chat", link "View jobs (N)", reference links named by job title.
- Mock `/api/auth/guest`, `/api/conversations`, `/api/meta` and `/api/chat`. A frame that fails its zod schema is dropped silently, so mock jobs need every required field (`why_matched` is a string, `onsite_days_per_week` is present).
- An SSE body with no `done` or `error` gives the interrupted state.
- Below 640px the nav links are hidden until "Menu" is pressed.
- There is no skip link in the layout yet; the 05-14 keyboard walk expects one.

## Not proven

- Nothing ran against the real backend or a model. The stream was mocked everywhere, so proxy buffering and real disconnect timing are untested.
- The failed-first-turn match can be wrong in one case: the send never reached the server and another tab sent the identical first message in the same window. `ChatMessageView` has no `turn_key`; adding it (backend) would make the match exact.
- Screen-reader announcements, 200% zoom, dark theme and contrast were not checked here.
- IME composition is tested with synthetic key events only.

## Self-Check: PASSED
