---
phase: 05-grounded-agent-memory-mvp-launch
plan: "11"
subsystem: web
tags: [theme, dark-mode, accessibility, contrast]
requires: ["05-10"]
provides:
  - "System/Light/Dark setting stored in localStorage `rk-theme`, applied as data-theme before first paint"
  - "One <main id=\"main\"> in the layout and a skip link"
  - "One global focus ring; reduced-motion rules; semantic colour tokens for both themes"
affects: [05-14]
key-files:
  created:
    - web/src/lib/theme.ts
    - web/src/components/skip-link.tsx
    - web/src/components/theme.test.tsx
    - web/src/components/contrast.test.ts
  modified:
    - web/src/app/globals.css
    - web/src/app/layout.tsx
    - web/src/app/providers.tsx
    - web/src/proxy.ts
    - web/src/components/search/settings-sheet.tsx
    - web/src/components/search/job-card.tsx
    - web/src/components/search/search-hero.tsx
    - web/src/components/ui
key-decisions:
  - "--primary is the UI-SPEC purple and replaces --brand"
  - "The layout owns the only <main>; pages render a div or fragment"
  - "proxy.ts sends the CSP nonce to the layout as the x-nonce request header; the policy is unchanged"
completed: 2026-12-23
---

# Phase 5 Plan 11: Theme and Accessibility Foundations Summary

Every route renders in light or dark from semantic tokens, with a System/Light/Dark setting in Search settings, no flash on load, a skip link and one focus ring.

## Commits

- bccc986: failing tests (93 of 93 failed)
- 31cb104: tokens, theme, setting, focus ring, reduced motion, skip link
- 5d56286: routes and components on tokens
- 4173f1e: destructive button dark hover
- 3bdce21: delete input width, hero buttons in dark

31cb104 does not pass on its own: the fixed-colour scan and `--brand` users are fixed in 5d56286.

## Colours

The UI-SPEC colours are used unchanged and pass.

Existing light colours changed to pass 4.5:1:

| Token | Old | New | Failing pair |
|---|---|---|---|
| destructive | #c92a2a | #bd2626 | on its own 15% tint, 4.31:1 |
| link (unused by any component) | #0075de | #006bcb | on surface, 4.19:1 |

The spec gives no dark value for the other tokens; they were chosen here (globals.css). `--brand-pressed` is now `--primary-pressed`; `--brand`, `--brand-foreground` and the unused chart and sidebar tokens are gone. `--overlay` is new.

## Deviations from plan

- **Single main:** it is in the layout, so `job-list.tsx` and every page changed too.
- **proxy.ts** (not listed): sets `x-nonce`.
- **components/ui** (not listed): per-component focus rings removed in favour of the global one; primary hover uses `--primary-pressed`; destructive hover tints lowered; sheet overlay uses a token, its transition is 150ms and its close button is 44px.
- **More files than listed:** filter chips, search bar, results, relax, alerts, chat components, skip dialog, preferences, profile editor, memories.
- **Contrast test** (asked for by the orchestrator): `contrast.test.ts` reads the hex tokens from globals.css. Its pair list is written by hand, so a new pairing needs a new row.
- The visible change beyond colour: primary buttons are purple, the chips' "Apply filter" button included; company names wrap instead of truncating; hero and suggestion buttons are 44px; status and error text has an icon.

## Checks

At 3bdce21, in `web/`: vitest 253 passed (14 files); typecheck, lint and Prettier check clean; `npm run build` succeeds. The fixed-colour inventory grep over `src/app` and `src/components` (tests excluded) is empty.

Throwaway scripts (not committed) drove the production build in Chrome with a mocked API:

- 14 states x 2 themes x 360, 768 and 1280px, then 640px: data-theme and color-scheme correct, one main, no horizontal overflow, no axe 4.14.1 WCAG 2.1 A/AA violations. The screenshots at 360 to 1280 were looked at.
- With all script files blocked, data-theme was already right when `<body>` appeared, for stored and system choices.
- Storage that throws, live OS change and a change from another tab work.
- Keyboard walk on 7 pages in both themes: skip link reached first and moves focus to main, also after client-side navigation; every stop had a 2px outline and none a second ring.
- Settings sheet, memory delete, account delete and skip dialog close and restore focus with and without reduced motion.
- `next dev` on every route plus a 404: no hydration or console errors other than the 404 itself.

## For 05-14

- Theme: `localStorage["rk-theme"]` = `light` | `dark` | `system`. Settings: button "Search settings", radiogroup "Theme" with radios "System", "Light", "Dark".
- **CSP:** every production page reports one `script-src` violation with `blockedURI: "eval"`. It is zod probing `Function("")` inside a try, not the theme script, and nothing breaks. Do not fail on it, or set `z.config({ jitless: true })`.
- **First Tab:** `/` autofocuses the search input (fine pointer) and `/onboarding` focuses its heading, so Tab from load does not start at the skip link. Focus the link first (or Shift+Tab to it).
- The combobox inputs (City filter) draw the outline on their wrapper, not the input. An outline check must look at `[data-slot="combobox-chips"]`.
- `/api/recommendations` returns the search response shape; saved items need `saved_at`. A response that fails zod shows "Couldn’t load jobs".
- Pages no longer have their own `<main>`; `getByRole("main")` is the layout's.
- axe can sample mid-transition colours; wait about 200ms after opening a dialog or popover.

## Open points

- Onboarding's step heading and other programmatically focused headings now show the focus ring (they had `outline-none`). On `/onboarding` it is visible on first load.
- Removable filter chips are still 32px high and their remove button 24px.
- Outline buttons keep the faint `--border` in light; their text identifies them, and 3:1 is only asserted for inputs, checked controls and focus rings.

## Not proven

- Nothing ran against the real backend.
- Screen reader output was not checked.
- 200% zoom was only emulated as a 640px viewport; real browser zoom was not tried.
- Only Chrome was used; no Firefox, Safari or forced-colours mode.
- Flash was checked by DOM state at body creation, not by capturing frames.
- Hover states were not checked in the browser; their contrast is covered only by the token test.

## Known Stubs

None.

## Self-Check: PASSED

The four created files exist and commits bccc986, 31cb104, 5d56286, 4173f1e and 3bdce21 are in `git log`.

## Review follow-ups (after the executor's report)

These replace the matching open points above.

- **CSP `eval` report: fixed.** `instrumentation-client.ts` sets zod's `jitless` before any schema is created. No CSP violation is left, so 05-14 needs no exception.
- **Onboarding heading:** takes focus only when the step changes, not on first load. The first Tab on `/onboarding` now reaches the skip link. `/` still autofocuses the search box.
- **Filter chips:** still look 32px high, but every target measures 44px. The "Add filter" menu items are 44px.
- **Search box on phones:** `flex-1` in a column squashed it below 44px on `/` and the results page. This predates 05-11. It now measures 44px at 360 and 1280.

Evidence: vitest 253 passed; typecheck, lint, Prettier and build pass; production build in Chrome with a mocked API, 14 page states x 2 themes x 3 widths = 84 cases, with no axe A/AA violations, overflow, console errors or CSP violations.
