---
phase: 06-better-results-launch-readiness
plan: "02"
subsystem: ingest
tags: [hacker-news, llm-extraction, expiry, security]
requires:
  - phase: 06-01
    provides: "dedupe keys, 'hn' ranked last in a group, regrouping on expiry"
provides:
  - "HN 'Who is hiring' source, off until HN_ENABLED=true"
  - "extract_comment: typed, grounded and cached extraction"
  - "RawJob.expires_at: a source-provided date wins in the TTL sweep"
  - "ranker hn-estimate (no spend)"
affects: [06-12]
tech-stack:
  added: []
  patterns: ["Model output is checked against its source text before it is cached or stored"]
key-files:
  created:
    - backend/ranker/ingest/hn_extract.py
    - backend/ranker/ingest/sources/hn.py
    - backend/tests/test_hn_extract.py
    - backend/tests/test_sources_hn.py
    - backend/tests/fixtures/hn_threads.json
    - backend/tests/fixtures/hn_item.json
  modified:
    - backend/ranker/ingest/expiry.py
    - backend/ranker/ingest/store.py
    - backend/ranker/ingest/normalize/job.py
    - backend/ranker/ingest/sources/base.py
    - backend/ranker/worker/scheduler.py
    - backend/ranker/llm/errors.py
    - backend/ranker/llm/client.py
    - backend/ranker/cli.py
    - backend/config/sources.yaml
    - docs/decisions/0001-sources.md
key-decisions:
  - "An on-site HN role in a named place the rules cannot put in India counts as abroad"
  - "A request the provider refuses (400 or 402) is never cached as an empty comment"
  - "An outage is a full round of 4 failed calls; one failing comment does not stop the run"
requirements-completed: []
completed: 2026-12-24
---

# Phase 6 Plan 02: Hacker News Source Summary

**HN hiring comments become jobs through one checked, cached LLM call per comment. Every job links to its HN comment and expires 45 days after the thread. The source is off by default, and no LLM call was made.**

## Commits

| Task | Commits |
|---|---|
| 1. Extraction | 680bcd8 (tests), a12a22d |
| Security review fix | 66eeba8 (tests), 501a2ad |
| 2. Adapter and expiry | edd4d14 (tests), 46f3253 |
| 3. Estimate and ADR | 5d50e7e (tests), 7307071 |

## Live estimate

Run once against the public HN API, with an empty scratch database and no LLM key, using the production model name:

| Item | Value |
|---|---|
| Threads | 1 (50716606) |
| Comments / cached / new calls | 227 / 0 / 227 |
| Model | anthropic/claude-haiku-5.5 |
| Input tokens | about 251,924 |
| Extraction cost | expected $0.0536, worst $0.3909 |
| Follow-on enrichment | expected $0.0340, about 295 jobs |

The worst case is every call filling 1,500 tokens with unusable output and being retried once. The month-to-date line read $0 because the database was empty; it is not the production figure. `llm_calls` and `llm_enrichment_cache` still had 0 rows afterwards.

## Security review finding: confirmed and fixed

`looks_like_url` missed domains split by an invisible character, such as U+2060, U+00AD or U+FE0F. U+FE0F also passed the character check on the other fields, and `salary_text` had no character check. 18 new tests failed first.

- The URL check now ignores control, format and unassigned characters and combining marks (this includes U+034F and the variation selectors).
- Control, format and bidi characters drop the role, or only the salary when they are in the salary. A hidden domain in the salary still drops the role, as the plan says.
- A variation selector alone is allowed, because normal emoji carry one. Such text can stay in a field, but cannot hide a domain.
- Checked separately: of all Cc, Cf, Mn and Me characters that are not whitespace, none placed between "evil" and ".com" gets past the check.
- PROMPT_VERSION is unchanged: nothing has run live, so no cached results exist.

## Deviations from Plan

1. **[Rule 1] Refused requests.** Providers report "no credits" or a bad model name as `LLMOutputInvalid`. Following the plan literally would have cached every comment as empty during a billing lapse. The error now carries `request_rejected`, and extraction treats it as an outage. This touched `llm/errors.py` and both providers.
2. **[Rule 1] San Francisco.** The shared rules give this city no country and would have stored the job. The adapter now passes an "abroad" hint for a named place outside India, unless the role may be remote. Other sources and `cities.yaml` are unchanged.
3. **[Rule 2] Remote needs evidence.** `work_mode: remote` skips the geography rule, so it becomes `unknown` when the comment has no word for remote work.
4. **[Rule 2] Region from location.** For a remote role without a region, its location is used as the region hint, so "Remote, USA" is `us_only`.
5. **Outage rule.** The plan stops at the first `LLMUnavailable`. One comment that always times out would then block the rest every day. The run now stops when all 4 calls of a round fail. The budget rule is unchanged: it stops at once.
6. **[Rule 2] Unstorable characters.** NUL and lone surrogates are removed, since one would lose a whole batch.
7. `llm/client.py` gained `month_spend` for the estimate.

## Before 06-12

- **Existing TTL jobs may expire early once.** The sweep now reads `expires_at`. Rows whose content and posting date changed after an earlier sweep still hold the old date. No migration was allowed here. Clearing `expires_at` on active non-HN rows before the first sweep avoids it; the sweep fills it again.
- If one comment fails on every run, the run is always partial, so the 7-day rule for deleted comments never fires. The 45-day limit still applies.

## Checks

- Plan verify tests: 178 passed
- `ruff check`, `ruff format --check`, `pyright`: clean
- `ranker hn-estimate --help`: exit 0
- Full suite: 120 of 120 files, all 17 exit codes 0, no failures, 1 skipped

## Not proven

- Extraction quality and yield on real comments, and how many real roles the checks drop. The fake provider answered every test.
- Real token use and cost. 250 output tokens per comment and 1.3 roles per comment are assumptions.
- The HN API's rate limit, which is not documented.
- How many existing rows have a stale `expires_at`.

## Self-Check: PASSED
