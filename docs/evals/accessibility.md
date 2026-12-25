# Accessibility and layout audit (web)

- **Date:** 2026-12-25
- **Tested commit:** `529e9f7`, the new home page and look
- **Command:** `make web-a11y` (or `npm run test:a11y` in `web/`). First time: `npx playwright install chromium`.
- **Result:** 584 of 584 tests passed. No exceptions and no `test.fixme`.
- **Text over the moving background:** axe cannot judge text on a canvas. The brightest wave behind the text was measured from screenshots, one line was too dim and was fixed, and `contrast.test.ts` now covers it.
- **Before the redesign:** 584 of 584 passed on 2026-12-25, with the new pages `/evals`, `/admin` and the not-found page.
- **Before that:** at `93c4d66`, 460 of 460 tests passed. No exceptions and no `test.fixme`. One sentence on `/about` changed after this run.
- **Earlier run:** at `4d86b08`, 459 of 460 passed. "views and opens, search, refused" waits 5 s for the job page, and the local web server took 4.97 s to answer that one request. The cause of the delay is not known.

This is an automated check of the cases below. It is not a conformance claim; see [Limits](#limits).

## Method

- Playwright 1.66.1 with its own Chromium (headless), and axe through `@axe-core/playwright` 4.14.1.
- Production build served by `next start` on port 3100. No retries.
- **API mocked** in the browser with synthetic data (`web/e2e/fixtures/api-mocks.ts`).
- **axe:** rules tagged `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, colour contrast included. Zero violations required. Items axe marks "incomplete" (needs a human) are not checked.
- **Widths:** 360, 768 and 1280 CSS px. **Themes:** light and dark.
- **Overflow:** the document is no wider than the window, and no job card, empty state or dialog has content sticking out.
- **200% zoom** is emulated as a 640 x 720 viewport at device scale 2 (a 1280 px window at 200%).
- **Keyboard** (360 and 1280, both themes):
  - The first Tab after load reaches the skip link, and Enter moves focus to `#main`. On `/` the search box takes focus on load, so there the walk focuses the skip link directly.
  - Tab is pressed until focus returns to the start. Every visible, enabled control must be visited; a radio group or toggle group counts as one stop.
  - Every stop shows an outline of at least 2 px or a ring shadow, on the control or on the box that draws its ring.
  - Focus may not stay on one element (date and month inputs have several parts) or fail to come back.
  - City chip remove buttons are not Tab stops. The City filter test checks that Backspace removes the chip.
- **Dialogs:** open with Enter, focus stays inside, Escape closes and returns focus to the trigger. Delete dialogs focus Cancel first.
- **Targets:** primary controls must be hit at least 44 x 44 px, measured with `elementFromPoint`, so pseudo-element hit areas count. Light theme, 360 and 1280.
- **Every test** also fails on a console error (except the browser's own report of a failure that the test itself serves: 404 and 503 on `/jobs`, 422 and 503 for a next page, 403 for tracking), a page error, a `securitypolicyviolation` event, an `/api/` request with no mock, or a request to another host.

## Matrix

| Route | States | axe + overflow cases | 200% zoom cases | Keyboard walks |
|---|---|---|---|---|
| `/` search | initial, results, empty, degraded, loading, expired list, failed next page | 42 | 14 | 28 |
| `/onboarding` | upload, review draft | 12 | 4 | 8 |
| `/feed` | populated, empty, degraded, skipped with Undo, expired list | 30 | 10 | 20 |
| `/saved` | populated, empty, removed with Undo | 18 | 6 | 12 |
| `/chat` | new, streamed reply with jobs, degraded ranking, model unavailable, interrupted | 30 | 10 | 20 |
| `/profile` | memories, no memories, delete-memory dialog | 18 | 6 | 8 |
| `/jobs/[id]` | match from a search, match from the profile, guest, closed, not found, loading, error | 42 | 14 | 28 |
| `/about` | page | 6 | 2 | 4 |
| `/privacy` | page | 6 | 2 | 4 |
| **Total** | 34 states | **204** | **68** | **132** |

The delete-memory dialog is walked in the dialog tests instead.

The other 56 tests: menu at 360 px (2), City and Add filter popovers with axe (4), five dialogs at two widths and two themes with axe and overflow (20), 44 px targets, the footer links included (22), chat layout (2), and skip then undo with a fast and a slow reply (2): focus goes to Undo after the dialog closes, and back to the card after Undo; and views and opens on search and the feed, recorded or refused (4): a refused tracking request leaves the list, the links and the session alone.

## Results

| Route | Theme | axe violations | Overflow (360, 768, 1280) | 200% zoom | Keyboard |
|---|---|---|---|---|---|
| `/` search | light | 0 | none | pass | pass |
| `/` search | dark | 0 | none | pass | pass |
| `/onboarding` | light | 0 | none | pass | pass |
| `/onboarding` | dark | 0 | none | pass | pass |
| `/feed` | light | 0 | none | pass | pass |
| `/feed` | dark | 0 | none | pass | pass |
| `/saved` | light | 0 | none | pass | pass |
| `/saved` | dark | 0 | none | pass | pass |
| `/chat` | light | 0 | none | pass | pass |
| `/chat` | dark | 0 | none | pass | pass |
| `/profile` | light | 0 | none | pass | pass |
| `/profile` | dark | 0 | none | pass | pass |
| `/jobs/[id]` | light | 0 | none | pass | pass |
| `/jobs/[id]` | dark | 0 | none | pass | pass |
| `/about` | light | 0 | none | pass | pass |
| `/about` | dark | 0 | none | pass | pass |
| `/privacy` | light | 0 | none | pass | pass |
| `/privacy` | dark | 0 | none | pass | pass |

Chat layout: the jobs pane is beside the transcript at 1280 px and below the composer at 360 px, where the focused composer and Send are in view and uncovered.

## Defects found and fixed

| Defect | Where seen | Fix |
|---|---|---|
| An example-query button did not wrap: the page was 366 px wide | `/` initial, 360 px | `search-hero.tsx` |
| The same buttons stuck out of the empty-state card (355 px against a card edge of 344 px) | `/` empty, 360 px | `results-list.tsx` |
| The City chip's remove button had no accessible name (axe `button-name`) | City filter popover | `ui/combobox.tsx`: "Remove {city}" |
| A month input's picker icon stop had only the browser's thin ring | `/onboarding` review | `globals.css` |
| Hydration mismatch (React #418) when the job count arrived before the search page hydrated; 10 of 180 runs | `/` initial | `search-hero.tsx`, test in `search-hero.test.tsx` |

## Evidence that the checks can fail

Each fault was added temporarily, caught, and reverted.

| Fault | Caught by |
|---|---|
| Light `--muted-foreground` changed to `#9a988f` | axe `color-contrast` (2.89:1), 3 light cases of `/feed` populated; the 3 dark cases passed |
| Footer text `min-width: 500px` | overflow, the 2 cases at 360 px |
| Footer text `min-width: 700px` | 200% zoom, 2 cases |
| `textarea:focus-visible { outline: none }` | keyboard, 4 `/chat` walks |
| `/api/meta` mock removed | "unmocked request" |
| `new Function("")` inside `try` | `securitypolicyviolation script-src eval` |

## Limits

- The API is mocked. Nothing here ran against the real backend or a model.
- Chromium only. No Firefox, Safari, real phone or forced-colours mode.
- 200% zoom is emulated by viewport width; real browser zoom and text-only zoom were not tried.
- No screen reader testing. Accessible names are checked by axe and by the test locators, not by listening.
- axe finds only some WCAG problems. Reading order, the wording of labels and errors, and announcements need a person.
- Focus rings are checked for presence, not for contrast or clipping. `contrast.test.ts` covers ring colour against the theme tokens.
- Hover states are not audited.
- Not every state exists here: save or delete failures, rate limits and search errors are outside the matrix (only the job page and a failed next page of a search are covered).
- CI runs the same spec on every push; it last passed at `cb8aae2`.
