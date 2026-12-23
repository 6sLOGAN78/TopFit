---
phase: 05-grounded-agent-memory-mvp-launch
plan: "14"
subsystem: web
tags: [accessibility, playwright, axe, ci]
requires: ["05-11", "05-15"]
provides:
  - "web/e2e/a11y.spec.ts: 264 real-browser tests against a mocked API"
  - "make web-a11y and a CI step in the web job"
  - "docs/evals/accessibility.md"
affects: [05-16]
tech-stack:
  added: ["@playwright/test ~1.66.1", "@axe-core/playwright ~4.14.1"]
key-files:
  created:
    - web/playwright.config.ts
    - web/e2e/a11y.spec.ts
    - web/e2e/fixtures/api-mocks.ts
    - web/src/components/search/search-hero.test.tsx
    - docs/evals/accessibility.md
  modified:
    - web/src/components/search/search-hero.tsx
    - web/src/components/search/results-list.tsx
    - web/src/components/ui/combobox.tsx
    - web/src/app/globals.css
    - .github/workflows/ci.yml
key-decisions:
  - "Never reuse a running server: it could be serving other code"
  - "CI starts the build the web job already made (A11Y_SKIP_BUILD=1)"
  - "The loading case never answers the search request, instead of delaying it"
completed: 2026-12-23
---

# Phase 5 Plan 14: Browser Accessibility Audit Summary

Playwright and axe check every route state at three widths and two themes, plus zoom, keyboard, dialogs, targets and chat layout; five product defects were found and fixed.

## Commits

- 63e583b: fixes for the defects, with the hydration unit test
- 0249098: Playwright, axe, mocks, spec, make target, CI step, ignore files
- f23eb9e: Backspace chip removal assertion (tested commit)
- A docs commit with the report and this file

The spec was written first and run against the unfixed code; the fixes are committed ahead of it so that both commits pass.

## Checks

At f23eb9e, in `web/`, from a clean `.next`:

| Check | Result |
|---|---|
| vitest | 254 passed, 15 files |
| typecheck, lint, Prettier | pass |
| `npm run build` | pass |
| `npm run test:a11y` | 264 passed, run 1 61 s, run 2 63 s (8 workers) |

Flakiness, at 0249098's code: `--repeat-each=4` gave 1056 of 1056; CI mode on 4 cores gave 264 of 264 with 8 workers (125 s) and with 2 workers (144 s).

The web image built from 0249098 contains no Playwright or axe files. No backend file changed.

The 15 minute CI timeout is unchanged: the step adds the browser install and about 2.5 minutes.

## Defects found and fixed

1. `search-hero.tsx`: example buttons did not wrap; `/` overflowed at 360 px (366 px wide).
2. `results-list.tsx`: the same buttons stuck out of the empty-state card at 360 px. The first overflow check missed this; it now measures cards, empty states and dialogs too.
3. `ui/combobox.tsx`: the chip remove button had no accessible name. It is now "Remove {city}" (new name, no visible change).
4. `globals.css`: a month input's picker icon stop had no app focus ring.
5. `search-hero.tsx`: React #418 on `/`. The header loads `meta` and could have it before the Suspense boundary hydrated, so the client rendered the count over the server's skeleton. 10 of 180 runs failed before the fix, 360 of 360 passed after; `search-hero.test.tsx` reproduces it deterministically and failed before the fix.

## Proof the spec can fail

Contrast, overflow (360 px and zoom), focus ring, unmocked request and CSP faults were each injected, caught and reverted. The table is in the report.

## Deviations from plan

- **Files beyond the list:** `search-hero.tsx`, `results-list.tsx`, `ui/combobox.tsx`, `search-hero.test.tsx`, `web/.gitignore`, `web/.dockerignore`, `web/eslint.config.mjs`. The listed component files other than `globals.css` needed no change.
- **Server:** `reuseExistingServer` is always false (the plan allowed reuse outside CI).
- **Loading state:** the request is held open rather than delayed 1.5 s, so the skeleton cannot vanish during the audit.
- **Wider than planned:** zoom runs on all 19 states, not the first per route; keyboard walks run on 18 states at two widths; dialogs, popovers, menu and targets have their own tests.
- **No 60-Tab cap:** the cap follows the number of controls on the page.

## Notes

- `next start` warns that it does not support `output: standalone`. It serves the app, but the image runs `server.js`, so the tests do not exercise the exact runtime server.
- Locally, one run after a CSS edit failed as if the build still had the old CSS. Deleting `.next` cleared it. I suspect Turbopack's build cache but did not confirm it. CI builds from a fresh checkout.

## Not proven

- CI has not run: nothing was pushed. `npx playwright install --with-deps chromium` on the runner and the step's duration there are untested.
- Mocked API only; nothing ran against the real backend.
- Chromium only; no screen reader; 200% zoom emulated by viewport width.
- The limits in docs/evals/accessibility.md apply.

## Known Stubs

None.

## Self-Check: PASSED

The five created files exist and commits 63e583b, 0249098 and f23eb9e are in `git log`.
