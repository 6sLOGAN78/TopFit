---
phase: 03-hybrid-search-eval-baseline
reviewed: 2026-12-20T12:16:44Z
depth: standard
files_reviewed: 32
files_reviewed_list:
  - backend/config/ranking.yaml
  - backend/ranker/api/search.py
  - backend/ranker/search/models.py
  - backend/ranker/search/parse.py
  - backend/ranker/search/service.py
  - backend/ranker/search/sql.py
  - backend/ranker/spike/bench_clone.py
  - backend/ranker/spike/bench_explain.py
  - backend/ranker/spike/bench_synth.py
  - backend/ranker/spike/fallback_share.py
  - backend/tests/test_api_search.py
  - backend/tests/test_bench_synth.py
  - backend/tests/test_fallback_share.py
  - backend/tests/test_parse_fallback.py
  - backend/tests/test_parse_rules.py
  - backend/tests/test_search_filters.py
  - backend/tests/test_search_lexical.py
  - backend/tests/test_search_logs.py
  - backend/tests/test_search_rrf.py
  - backend/tests/test_search_setaside.py
  - backend/tests/test_search_vector.py
  - bench/README.md
  - bench/compose.local.yaml
  - bench/local.sh
  - web/src/components/search/filter-chips.tsx
  - web/src/components/search/search-page.tsx
  - web/src/lib/api/types.gen.ts
  - web/src/lib/api/zod.gen.ts
  - web/src/lib/filters.test.ts
  - web/src/lib/filters.ts
  - web/src/lib/search-params.test.ts
  - web/src/lib/search-params.ts
findings:
  critical: 2
  warning: 1
  info: 0
  total: 3
status: clean
resolved: 3
---

# Phase 3 code review

## Narrative Findings (AI reviewer)

The review covered the changes for plans 15–20 starting at 5157ead. Two issues affect the meaning of a search or the ability to reproduce the VM benchmark. One warning concerns data sent to the model.

### CR-01 · BLOCKER · Reversed posting-date constraints

`backend/ranker/search/parse.py:374–389`

I reproduced `python not posted in the last 7 days` yielding `posted_within_days=7` and `python posted before today` yielding `posted_within_days=1`. The scanner accepts a suffix even when its prefix explicitly reverses the time comparison. The SQL then drops the very jobs that match the request.

Guard the entire matched span against negation and upper bounds. Skip overlapping suffixes so the scanner cannot rediscover “today” or “last 7 days” inside an excluded phrase. Add negative tests alongside positive posting-window cases.

### CR-02 · BLOCKER · VM benchmark depends on a Git checkout

`backend/ranker/spike/bench_explain.py:167–168,220` and `bench/README.md:69–73`

The documented VM command runs in the slim API image. That image includes neither Git nor a checkout, and the command supplies no `BENCH_GIT_SHA`. The unhandled `git rev-parse` failure aborts the matrix before it emits results.

Prefer the supplied revision. Handle a missing executable and nonzero Git exit by returning a clearly marked unknown revision. Pass the deployed image revision in the runbook when available and test the no-Git path.

### WR-01 · WARNING · Posting-window numbers can trigger model fallback

`backend/ranker/search/parse.py:618–636`

I reproduced `fallback_fragment("python fintech last 7 days")` returning `fintech 7`. Rules consume the date phrase, then the numeric trigger reads the original query and strips the unit from the number. This can cause an unnecessary model call and suggest an unintended salary. Plan 15 explicitly preserved the trigger logic, so address this in a follow-up.

Carry consumed recency token indexes into numeric extraction and exclude those indexes only. Test a date with unresolved role words and another with independent salary hints. Recalculate fallback shares after changing the trigger.

## Resolution on 2026-12-20

All three findings above describe the initial review. No open findings remain.

- CR-01 and CR-02 were addressed in 782d69d. The six new regressions failed before the fixes, then all 49 parser rules and synthetic benchmark tests passed.
- WR-01 was addressed by removing recognized posting windows before the existing trigger runs. Independent numbers are preserved. The new regression failed before the fix and passed afterward. The 326-query offline report was identical, including the sample fragments.
- Ruff, formatting and Pyright passed after the fixes.
