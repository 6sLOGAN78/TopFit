---
phase: 06-better-results-launch-readiness
plan: "08"
subsystem: infra
tags: [security, ci, pip-audit, npm-audit, dependencies]
requires:
  - phase: 06-00
    provides: "CI job names and a free `audit` make target"
provides:
  - "security/audit.py: pass or fail decision over pip-audit, npm audit and a bundled-library table"
  - "Dated ignore entries (at most 90 days) that fail CI when expired, unused or fixable"
  - "Audit steps in the backend and web CI jobs, a daily workflow and `make audit`"
affects: [06-09, 06-12]
tech-stack:
  added: ["pip-audit 2.10.1 (through uvx, not a project dependency)"]
  patterns: ["Exit 0 pass, 1 policy failure, 2 no usable answer"]
key-files:
  created: [security/audit.py, security/audit-ignores.json, security/README.md, .github/workflows/audit.yml, backend/tests/test_audit_policy.py]
  modified: [.github/workflows/ci.yml, Makefile, web/package.json, web/package-lock.json]
key-decisions:
  - "audit.py runs the tools itself (--run), so the retry logic exists once instead of in every workflow step"
  - "Hold minimatch at 11.0.21, already in our lock, instead of 11.0.22 published the day before"
requirements-completed: ["SEC-08"]
completed: 2026-12-23
---

# Phase 6 Plan 08: Dependency Audits Summary

**CI now fails on any known Python or npm vulnerability. The only two exceptions, both in Pillow 13.0.0, expire on 2027-01-22.**

The workflows have not run on GitHub. Nothing was pushed.

## Audit results

| Audit | Before | After |
|---|---|---|
| pip-audit | 1 advisory (Pillow) | 1, accepted until 2027-01-22 |
| npm, full tree | 10 vulnerable packages (2 critical, 3 high, 5 moderate) | 0 |
| npm, production only | Failing | 0 |
| Bundled libraries | Not checked | 1 row, accepted until 2027-01-22 |

## Accepted risks

| Advisory | Where | Reason | Why we are not exposed | Expires |
|---|---|---|---|---|
| GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940 | `audit-ignores.json` | ImageMath divide crash, no fixed Pillow release | Nothing in our code, fastembed or pypdf uses ImageMath | 2027-01-22 |
| CVE-2026-111497 | Bundled table in `security/README.md` | The Pillow wheel ships Brotli 1.2.0; 13.0.0 is the latest release | Only `PIL._imagingft` reaches Brotli, and it is never loaded | 2027-01-22 |

Both advisories were queried again on 2026-12-23. A test checks that neither Pillow module is loaded by importing the embedder or extracting PDF text.

## Task commits

1. **Task 1, failing tests:** `4253bd7`
2. **Task 1, policy script and dated entries:** `748f609`
3. **Task 2, npm fixes and CI:** `aaa6cf0`

## npm changes

`shadcn` moved to devDependencies. Overrides changed five locked entries:

| Package | Under | Before | After |
|---|---|---|---|
| cross-spawn | everywhere | 7.0.6 | 7.1.2 (the only version new to the lock) |
| js-yaml | @hey-api/json-schema-ref-parser | 4.2.0 | 4.3.2 |
| semver | @hey-api/shared | 7.8.4 | 7.8.6 |
| minimatch | @ts-morph/common | 10.2.6 | 11.0.21 |
| minimatch | @typescript-eslint/typescript-estree | 11.0.9 | 11.0.21 |

## Checks

| Check | Result |
|---|---|
| `make audit` | Exit 0 |
| Same audit commands on Python 3.12 from `backend/` (pip and bundled) | Exit 0 |
| Same, dated 2027-01-23 | Exit 1 for both exceptions |
| Policy tests | 47 passed |
| ruff, format, pyright | Clean |
| Full backend suite | 117 of 117 files, all 17 exit codes 0 |
| Web: npm ci, gen:api with no diff, lint, format, typecheck, build | Clean |
| Web unit tests | 264 passed |
| Browser accessibility tests | 276 passed with 2 workers |

The browser tests failed in two earlier runs with the default worker count (5, then 16 failures, almost entirely different tests). The second run's errors were all 30 s timeouts, with the machine's load average reaching 64. The first run's errors were not inspected.

## Deviations from Plan

1. **No filelock upgrade.** Commit `a059cf0` had already locked 4.7.0, which has no advisories. `backend/uv.lock` is unchanged.
2. **`npm audit fix` was not run**, on the orchestrator's instruction. It would have handled `minimatch`, so two narrow overrides do that instead.
3. **The lock file was edited by hand after npm generated it.** npm chose `minimatch` 11.0.22 and `@isaacs/nonrecursive-glob-match` 1.1.10, both published on 2026-12-22, and kept the vulnerable nested `js-yaml`. `npm ci` and `npm ls` accept the edited file. Running `npm install` with npm 10 adds six optional `@tailwindcss/oxide-wasm32-wasi` entries, which were left out.
4. **`audit.py` has `--run` and `--retry-wait`**, which the plan did not list. `--run` must come after the report path, because Python 3.10's argparse rejects it before.
5. **The script supports Python 3.10**, because the plan's verify command uses the system `python3`, which is 3.10 here.
6. **`make audit` leaves its small reports in a new temp directory.** A cleanup step with `rm -rf` was blocked by a safety check, so the target deletes nothing.

## Not proven

- Neither workflow has run on GitHub, and `actionlint` is not installed here. The YAML parses, and the existing jobs keep their `needs` and `if`.
- The daily schedule starts only once `audit.yml` is on `main`.
- The lock file was tested with Node 22 and npm 10, not with CI's Node 24.24.0.
- The exposure test imports fastembed but does not load the embedding model.
- Bundled native libraries that are not in the table are not scanned.

## Next Phase Readiness

A new advisory will now block deploys until it is upgraded or given a dated entry. Both Pillow entries need a review by 2027-01-22, or as soon as a new Pillow is released.

## Self-Check: PASSED

All listed files and commits exist.
