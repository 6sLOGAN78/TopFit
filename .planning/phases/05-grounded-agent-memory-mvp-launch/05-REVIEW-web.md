---
phase: 05-grounded-agent-memory-mvp-launch
reviewed: 2026-12-23T00:00:00Z
depth: standard
files_reviewed: 26
files_reviewed_list:
  - web/src/components/chat/use-chat.ts
  - web/src/lib/chat-stream.ts
  - web/src/components/chat/transcript.tsx
  - web/src/components/chat/chat-jobs.tsx
  - web/src/components/chat/composer.tsx
  - web/src/app/chat/page.tsx
  - web/src/app/providers.tsx
  - web/src/app/layout.tsx
  - web/src/app/profile/page.tsx
  - web/src/app/onboarding/page.tsx
  - web/src/app/monitoring/route.ts
  - web/src/components/profile/memories.tsx
  - web/src/components/profile/preferences.tsx
  - web/src/components/profile/profile-editor.tsx
  - web/src/components/search/job-card.tsx
  - web/src/components/search/settings-sheet.tsx
  - web/src/components/search/site-header.tsx
  - web/src/components/search/search-hero.tsx
  - web/src/components/skip-link.tsx
  - web/src/lib/monitoring.ts
  - web/src/lib/server-log.ts
  - web/src/lib/theme.ts
  - web/src/instrumentation.ts
  - web/src/instrumentation-client.ts
  - web/src/proxy.ts
  - web/next.config.ts
findings:
  critical: 0
  warning: 2
  info: 6
  total: 8
status: issues_found
---

# Phase 5: Code Review Report (web)

**Range:** `6556ad1^..HEAD`, `web/` only (generated `web/src/lib/api` skipped)
**Depth:** standard. Findings come from reading the code and the backend it calls. No tests were run and no failure was reproduced in a browser.

## Summary

No Critical issue found. Two Warnings: the onboarding form can silently override or permanently re-save memory values, and keyboard focus is lost on every retry button in the new screens.

Checked with no finding:
- Model, job and memory text is rendered as React text only. Job links are limited to `http(s)`.
- `/monitoring` is not an open proxy: `handleTunnelRequest` with no options allows only the server's own DSN. Caddy caps the body at 256 KB (`deploy/Caddyfile`).
- The Sentry scrubber is an allow-list. I found no personal-data path through it.
- SSE parsing handles split UTF-8 and split CRLF frames.
- The theme code has no hydration or storage-failure problem that I could trace.

## Warnings

### WR-01: Onboarding writes back every preference from a stale draft, overriding or resurrecting memories

**File:** `web/src/app/onboarding/page.tsx:102-103` (draft taken at `:84-85`, form at `:232`)

**Issue:** The draft's `preferences` are the effective values (baseline plus memory effects), read once when step 1 is left. `save()` sends all of them with `readPreferences(form)`. `PreferenceForm` avoids exactly this ("an untouched field must never be written back"), but onboarding does not. The server treats the submitted set as what the user now wants to see (`backend/ranker/services/profiles.py:172-184`, `memory.py` `reconcile_explicit_edit`).

**Failure scenario A (memory overridden):**
1. Open `/onboarding` and continue to the review step. `remote_types` is `[]`.
2. In another tab, tell chat "only remote jobs". A memory with `remote_types: remote` is stored.
3. Finish onboarding without touching Work arrangement.
4. The client sends `remote_types: []`. The server computes `removed = shown - wanted = {remote}` and sets `overridden_at` on the effect. The preference is gone for good, and the user never saw it.

A salary memory is overridden the same way.

**Failure scenario B (deleted memory comes back):** A memory sets `exclude_industries: fintech` when the draft is read. The user deletes it in another tab, then submits. `fintech` is no longer a memory effect, so it is stored in the user's saved baseline.

The review step can stay open for minutes, and background memory extraction can also land in that time.

**Fix:** Send only changed fields, rebased on a fresh read, as `PreferenceForm.save()` does. Export `toValues`, `rebase` and `same` from `preferences.tsx` and use them:
```ts
const base = toValues(draft.preferences ?? {});
const mine = toValues(readPreferences(form));
const changed = keys.filter((k) => !same(mine[k], base[k]));
const { data } = await getProfileApiProfileGet({ throwOnError: true });
const merged = rebase(base, mine, toValues(data.preferences ?? {}));
await updateProfileApiProfilePut({
  body: {
    profile,
    ...(changed.length
      ? { preferences: Object.fromEntries(changed.map((k) => [k, merged[k]])) }
      : {}),
  },
  throwOnError: true,
});
```

### WR-02: Focus drops to `<body>` after "Try again" and "Retry", and after a failed Save or Skip

**File:** `web/src/components/chat/transcript.tsx:52-56` and `:123-127`; `web/src/app/chat/page.tsx:49`, `:67`; `web/src/components/chat/chat-jobs.tsx:42`, `:49`, `:52-61`

**Issue:** Each of these buttons is removed or natively disabled by its own click, and nothing moves focus.
- Transcript "Try again": `run()` patches `notice: undefined`, so the focused button unmounts. A keyboard user's next Tab starts from the top of the page. No status is announced either until the first `tool_status` event.
- "Couldn't load this chat" and "Couldn't load your chats": `open()` resets `loading`, and a refetch with no data clears the error, so both notices unmount.
- Job card "Retry": `mutate` clears `isError`, so the alert and its button unmount. If it fails again, focus stays on `<body>`.
- Job card "Save" or "Skip": the control is disabled while pending. Focus is restored on success only.

`composer.tsx:25-29` already handles this for Send and Stop. The static-state axe and keyboard walks cannot see it.

**Fix:**
- After a transcript retry, focus the composer, or a `tabIndex={-1}` container on that turn.
- After a load retry, focus the select or the `h1`.
- On the job card buttons, use `focusableWhenDisabled`, keep the Retry button mounted while pending, and focus the card heading in `onSettled`.

## Info

### IN-01: A stopped or abandoned first turn never appears in the conversation list

**File:** `web/src/components/chat/use-chat.ts:335`

**Issue:** `if (outcome === "aborted") return;` skips `refreshList()`. Press Stop on the first message of a new chat, or switch conversations while it streams: the server has created the conversation, but the dropdown does not list it. `stop()` does not refresh either, and the query has no focus refetch.

**Fix:** Call `refreshList()` before the early return. If the server may not have committed yet, also refresh on the dropdown's focus.

### IN-02: Session expiry during a preference save discards the edits

**File:** `web/src/app/profile/page.tsx:83`, `web/src/components/profile/preferences.tsx:243`

**Issue:** If the fresh GET or the PUT returns 401 or 403, the interceptor sets the session query to `null`, and `!sessionFailed && ...` unmounts the form. "Couldn't save your preferences. Your changes are still here." is never shown, and the typed values are gone. Dropping the old owner's data is deliberate, but the user gets no explanation.

**Fix:** Show a "Your session expired, your changes were not saved" message in the failed state.

### IN-03: The delete-memory preview omits the salary that will take over

**File:** `web/src/components/profile/memories.tsx:103-126`

**Issue:** With memory A "at least 10 LPA" and a newer memory B "at least 20 LPA", both stay active and the newest wins. Deleting B shows "will no longer require a minimum salary of ₹20 LPA, unless you also saved it yourself". It does not say that the minimum becomes 10 LPA.

**Fix:** For `min_salary_inr_annual`, when another memory holds a different amount and the current value is this one, name that amount.

### IN-04: An invalid stream frame is dropped silently

**File:** `web/src/lib/chat-stream.ts:179`, `:212`

**Issue:** `useChat` never passes `onInvalid`. If a `jobs` frame fails zod validation (for example, the API is deployed with a new enum value before the web app), a later `done` still marks the reply complete. It then shows raw `[[job:N]]` text with no cards and no notice. An invalid `done` frame shows "Connection interrupted".

**Fix:** Pass `onInvalid` and mark the turn with a short "Some results could not be shown" notice.

### IN-05: "Job saved." is probably not announced

**File:** `web/src/components/chat/chat-jobs.tsx:24-35`

**Issue:** The `role="status"` element is mounted with its text already inside. Screen readers often ignore a live region added that way, and focus moves to the job heading, not to this text. This was not tested with a screen reader.

**Fix:** Keep an always-mounted status element and change its text, as `job-list.tsx` does.

### IN-06: `SENTRY_ENVIRONMENT` never reaches the browser

**File:** `web/src/lib/monitoring.ts:99`

**Issue:** `process.env.SENTRY_ENVIRONMENT` has no `NEXT_PUBLIC_` prefix, so it is undefined in the client bundle. Browser events take the SDK's default environment whatever the server is set to.

**Fix:** Add a build-time `NEXT_PUBLIC_SENTRY_ENVIRONMENT`, or note that browser events are production only.

## Not read in full

- Read as diff only: `components/ui/*`, `feed/job-list.tsx` (first part also read), `search/filter-chips.tsx`, `relax-suggestions.tsx`, `results-list.tsx`, `search-alerts.tsx`, `search-bar.tsx`, `app/page.tsx`, `globals.css`, `package.json`, `playwright.config.ts`, `eslint.config.mjs`.
- Tests read partly: `e2e/a11y.spec.ts` (about lines 1-250 and 338-600), `e2e/fixtures/api-mocks.ts` (first 80 lines), `chat.test.tsx`, `memories.test.tsx` (lines 225-466), `theme.test.tsx` (start only), `chat-stream.test.ts` (test names only).
- Tests not read: `contrast.test.ts`, `search-hero.test.tsx`.

No false pass was found in the test parts that were read.

---

_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
