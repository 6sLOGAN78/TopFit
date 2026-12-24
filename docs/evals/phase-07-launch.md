# Phase 7 launch evidence

**Status:** built and tested on the development computer. **Not deployed yet:** it waits for the owner's approval.

## Local checks (2026-12-24)

| Check | Result |
|---|---|
| Backend tests, lint, types | Full run at `7a33310`: two tests failed because they still listed the old migration and the old four tools. Both were updated and pass |
| Web tests, lint, types, build | 325 tests, clean |
| Browser accessibility matrix, with the account page and the comparison table | 520 of 520. The 24 cases for /privacy and /about passed again after their text changed |
| Chat scenarios with the real model | 14 of 14 in two runs, USD 0.199 ([details](agent.md)) |
| Security review of the commits | Three findings, all fixed: a deleted memory could come back, and two ways for old chat messages to change a profile |

## Not checked

- Migration 0017 on the production database, and the previous version on the new schema (rollback). The migration only adds two columns, a check and an index.
- Memory replacement with the real model. Its rules are tested with scripted answers.

## Live checks

To be filled in after the deploy, with a throwaway account that is deleted afterwards.
