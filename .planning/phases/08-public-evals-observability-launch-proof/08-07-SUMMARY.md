# 08-07 Summary: the public page /evals

**Done 2026-12-25.** Requirement: EVAL-09, complete once deployed. No paid calls.

- `ranker eval publish` turns a committed report into page data. It refuses unknown commits, uncommitted changes, stand-in models and AI ratings of the judge.
- `/evals` shows the latest result per suite, everything that missed its target, how to read it, and 8 runs from 6 commits.
- A test compares every published number with its report file.
- 584 of 584 browser checks pass.

**Deviations**
- The page is rendered per request like every page here, because the security header needs a fresh code each time. It makes no request for data.
- The five runs of 2026-12-23 come from the table in `mvp-launch.md`, marked as older reports.
- `/evals` compares the ranking with keyword search (1.03 times, target 1.15) and with the ranking without extras (0.67), because both are worse news than the headline number.
