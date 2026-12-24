# Phase 6 launch evidence

**Status:** all local checks pass. Everything that touches production is pending the owner's approval (plan 06-12).

## Local checks (2026-12-24, load test and browser matrix at `93c4d66`; the backend was tested again after the review fixes)

| Check | Result |
|---|---|
| Backend tests, lint, types, API description | 130 of 130 files, clean |
| Web tests, lint, types, build | 317 tests, clean |
| Browser accessibility matrix | 460 of 460 |
| Dependency audit | Pass, with accepted Pillow exceptions until 2027-01-22 |
| Backup scripts and a restore rehearsal with made-up data | 71 passed |
| Migrations up, down to 0014, and up again on an empty database | Pass |
| Migrations 0015 and 0016 while another connection writes jobs | 8 of 8 passed, after a deadlock was fixed |
| Previous version `bec980d` on the new schema (rollback) | Pass, except two tests that compare the schema with a fixed list |
| Ranking gate, nDCG@10 | 0.5692 against 0.5781, drop 0.0089 of the 0.02 allowed. Pass |
| Load test on a laptop | Guest and profile search pass, search during writes misses ([details](load-test.md)) |

## Live checks

| Check | UTC time | SHA | Result | Pass or miss |
|---|---|---|---|---|
| Provider confirmed | | | pending | |
| First backup, before the deploy | | | pending | |
| Retention workflow | | | pending | |
| Restore drill, with dump size | | | pending | |
| Deployed SHA | | | pending | |
| Smoke test, /about, /privacy, a job page, an impression | | | pending | |
| HN backfill: comments, calls, jobs, cost | | | pending | |
| Dedupe report | | | pending | |
| Logs report | | | pending | |
| Load test A, 3,000 and 46,000 jobs | | | pending | |
| Load test B, 3,000 and 46,000 jobs | | | pending | |
| Load test C, 3,000 and 46,000 jobs | | | pending | |
| Ranking gates and SPEC 10.4 deviations | | | pending | |
