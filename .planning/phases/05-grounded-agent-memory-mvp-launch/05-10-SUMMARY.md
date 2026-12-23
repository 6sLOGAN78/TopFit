---
phase: 05-grounded-agent-memory-mvp-launch
plan: "10"
subsystem: web
tags: [profile, memory, preferences, deletion, accessibility]
requires: ["05-08", "05-13"]
provides:
  - "/profile page: preferences, memories with confirmed delete, data deletion"
  - "Account deletion dispatches rk:private-data-cleared"
  - "Query keys [private, profile, owner] and [private, memory, owner]"
affects: [05-11, 05-14]
key-files:
  created:
    - web/src/app/profile/page.tsx
    - web/src/components/profile/memories.tsx
    - web/src/components/profile/memories.test.tsx
  modified:
    - web/src/components/profile/preferences.tsx
    - web/src/components/profile/profile-editor.tsx
    - web/src/components/search/settings-sheet.tsx
key-decisions:
  - "The preferences form saves only edited fields, rebased on a fresh GET, so memory values are never written back"
  - "The delete dialog never promises a removal outright, because the API does not expose the saved baseline"
completed: 2026-12-23
---

# Phase 5 Plan 10: Profile Page Summary

`/profile` shows editable preferences with memory-supplied values marked, the memory list with a confirmed delete, and the Phase 4 data deletion.

## Commits

- 7106baf: page, memory list, preferences form, deletion event
- b683f94: tests
- 2c470a3: brand colour on Save preferences

## How preferences and memories interact

GET /api/profile returns the effective preferences (saved baseline plus memory effects). PUT updates only the fields it receives and keeps memory-only values out of the baseline. So the form:

- sends only the fields the user changed;
- reads the profile again before saving and applies the user's edits to it, so a value whose memory was deleted elsewhere is not written back;
- on new server values, updates untouched fields and keeps edited ones, with a notice;
- marks fields "From your memories: ..." from the memory effects.

No backend change.

## Deviations from plan

- **Query keys** are `["private","memory"|"profile",owner]`; delete also invalidates `["private","conversations",owner]` and `["private","jobs",owner]`. The plan's `["memory"]` and `["conversations"]` were wrong.
- **Dialog copy** adds "unless you also saved it yourself". It says a value stays when another memory sets it, and that the salary will not change when a different amount applies.
- **TDD order:** the tests were written after the components. No failing run was recorded.
- **Extra file:** `profile-editor.tsx` (`Field` takes a `note`, linked by `aria-describedby`).
- `PrivacyControls` takes a `heading` level, so "Your data" is an h2 on this page.
- Profile and memory queries refetch on window focus, so a memory added by chat in another tab shows without a reload.
- **Copy not in the UI-SPEC:** "Profile", "Save preferences", "Saving…", "Add a resume or profile details", "From your memories: …", the sentence explaining it, "Your preferences changed elsewhere. Your unsaved edits are kept.", "Couldn’t save your preferences. Your changes are still here.", "Couldn’t load your profile.", "Couldn’t delete this memory.", "Does not change your preferences", "This memory does not change your preferences.", "Tell the chat what you want", "Delete memory", "Memory deleted.".

## Checks

At 2c470a3, in `web/`: vitest 130 passed (12 files, 17 new); typecheck, lint and Prettier check clean; `npm run build` succeeds. `git diff` against f1abf7c touches nothing in `backend/`, so the backend suite was not run.

A throwaway script (not committed) drove the production build in Chrome with a mocked API at 360, 768 and 1280px, before the colour change: no horizontal overflow; content column 640px at 768 and 1280; Cancel focused first; focus trapped; Escape returns to the Delete button; focus stays on Retry after a failure and on the pending button; two Enter presses sent one DELETE; focus then moved to the next row.

Account deletion has one entry point in the web app (`Deletion` in settings-sheet.tsx, used by the header sheet and this page). There is no login, register or logout UI. Session expiry replaces the guest without deleting; chat and this page key their state by owner.

## For 05-11

- New surfaces use semantic tokens. Check `text-destructive` on outline buttons and `bg-brand` with `has-checked:bg-brand-tint` in dark.
- Chat "Send", "Confirm deletion" styling and other default buttons use `--primary` (near-black), while search, onboarding and Save preferences use `--brand`. The UI-SPEC says primary is #5645d4.

## For 05-14

- Mock `/api/auth/guest`, `/api/profile` (GET, PUT), `/api/memory` (GET) and `/api/memory/{id}` (DELETE, 204).
- Names: headings "Profile", "Preferences", "What I remember", "Your data"; button "Save preferences"; buttons "Delete memory: {content}"; dialog "Delete this memory?" with "Cancel" and "Delete memory" ("Retry" after a failure); "Delete all my data".
- A save makes a GET before the PUT, and the PUT body holds only edited fields.

## Not proven

- Nothing ran against the real backend; the API was faked everywhere.
- The API does not say which values are in the saved baseline. A value set both by the user and by a memory is still marked "From your memories", and the dialog can only say "unless you also saved it yourself". An exact answer needs a backend field.
- Onboarding still submits every preference field. A memory deleted in another tab during onboarding would be saved as a preference.
- A memory deleted while a save is in flight could be written back by that save.
- Account deletion in one tab does not clear other open tabs.
- Screen-reader announcements, 200% zoom, dark theme and contrast were not checked.

## Known Stubs

None.

## Self-Check: PASSED

The three created files exist, and commits 7106baf, b683f94 and 2c470a3 are in `git log`.
