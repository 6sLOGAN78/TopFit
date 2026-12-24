---
phase: 06-better-results-launch-readiness
reviewed: 2026-12-24T06:59:15Z
depth: standard
files_reviewed: 60
files_reviewed_list:
  - .github/workflows/audit.yml
  - .github/workflows/ci.yml
  - backend/Dockerfile
  - backend/config/ranking.yaml
  - backend/config/sources.yaml
  - backend/migrations/versions/0015_feedback_vector.py
  - backend/migrations/versions/0016_job_impressions.py
  - backend/ranker/api/__init__.py
  - backend/ranker/api/interactions.py
  - backend/ranker/api/jobs.py
  - backend/ranker/cli.py
  - backend/ranker/ingest/dedupe.py
  - backend/ranker/ingest/enrich.py
  - backend/ranker/ingest/expiry.py
  - backend/ranker/ingest/hashing.py
  - backend/ranker/ingest/hn_extract.py
  - backend/ranker/ingest/normalize/job.py
  - backend/ranker/ingest/sources/base.py
  - backend/ranker/ingest/sources/hn.py
  - backend/ranker/ingest/store.py
  - backend/ranker/llm/client.py
  - backend/ranker/llm/errors.py
  - backend/ranker/llm/providers/anthropic.py
  - backend/ranker/llm/providers/openrouter.py
  - backend/ranker/search/config.py
  - backend/ranker/search/parse.py
  - backend/ranker/search/rank.py
  - backend/ranker/search/ratelimit.py
  - backend/ranker/search/retrieval.py
  - backend/ranker/search/service.py
  - backend/ranker/search/sql.py
  - backend/ranker/selfcheck.py
  - backend/ranker/services/erasure.py
  - backend/ranker/services/feedback_vector.py
  - backend/ranker/services/impressions.py
  - backend/ranker/services/interactions.py
  - backend/ranker/services/job_details.py
  - backend/ranker/services/log_budget.py
  - backend/ranker/services/recommendations.py
  - backend/ranker/settings.py
  - backend/ranker/tasks/consumer.py
  - backend/ranker/tasks/handlers.py
  - backend/ranker/tasks/queue.py
  - backend/ranker/worker/__main__.py
  - backend/ranker/worker/scheduler.py
  - deploy/Caddyfile
  - deploy/backup-repo/README.md
  - deploy/backup-repo/retention.yml
  - deploy/backup.env.example
  - deploy/backup.sh
  - deploy/bootstrap.sh
  - deploy/compose.prod.yaml
  - deploy/restore-drill.sh
  - web/src/app/jobs/[id]/page.tsx
  - web/src/app/privacy/page.tsx
  - web/src/components/feed/job-list.tsx
  - web/src/components/jobs/job-page.tsx
  - web/src/components/search/results-list.tsx
  - web/src/lib/impressions.ts
  - web/src/lib/session.ts
findings:
  critical: 0
  warning: 4
  info: 1
  total: 5
status: resolved
---

# Phase 6: Code Review Report

**Reviewed:** 2026-12-24T06:59:15Z
**Depth:** standard
**Files Reviewed:** 60
**Status:** issues_found

## Narrative Findings (AI reviewer)

## Summary

Scope: `bec980d..main`. No blocker was found. PostgreSQL rejects closed, merged and moved jobs on page one even when the in-memory index is out of date. The two deployment findings (WR-01, WR-02) matter most before this release.

Tests ran on a throwaway PostgreSQL 18 container with synthetic jobs. Production was not contacted and no paid LLM call was made.

## Warnings

### WR-01: The rollback command that deploy.sh prints fails after this release

**Classification:** WARNING
**File:** `deploy/deploy.sh:34` (command printed at line 40; `.env` changed at line 29)
**Issue:** A rollback runs `alembic upgrade head` from the old image. Migrations 0015 and 0016 do not exist in that image, so Alembic stops with `Can't locate revision identified by '0016'`. `set -e` then ends the script before `dc up`. The bad version keeps running, while `.env` already names the old tag. `docs/runbook.md` has no other rollback procedure.
**Proof:** A database at 0016 plus the `bec980d` backend: `alembic upgrade head` exits with 255 and that message. The script itself is older than this phase, but this release adds migrations, so it is affected.
**Fix:** Add a way to skip the migration, and print it in the rollback line. The two migrations only add things or widen a check, so by reading, the old code should run on the new schema.
```bash
if [ "${SKIP_MIGRATE:-0}" != 1 ]; then
  dc run --rm api alembic upgrade head
fi
# ...
echo "... Rollback: SKIP_MIGRATE=1 IMAGE_TAG=${PREVIOUS_IMAGE_TAG:-<previous>} ./deploy.sh"
```

### WR-02: Migrations 0015 and 0016 deadlock with a running import

**Classification:** WARNING
**File:** `backend/migrations/env.py:39-42`, `backend/migrations/versions/0015_feedback_vector.py:25`, `backend/migrations/versions/0016_job_impressions.py:13`
**Issue:** Alembic runs both migrations in one transaction. 0015 updates `jobs` and keeps those row locks and the `search_generation` row lock. An import statement then takes its table lock on `jobs` and waits for a row. 0016 needs `SHARE ROW EXCLUSIVE` on `jobs` for its foreign key, so each waits for the other. Meanwhile 0015 also holds `ACCESS EXCLUSIVE` on `interactions`, so saves, skips and `/saved` on the old API hang until PostgreSQL resolves the deadlock (about 1 s).
**Proof:** 3,000 jobs with `expires_at` set, and a loop using the real `store.touch_unchanged` statement. The deadlock occurred in 8 of 8 runs. The import transaction was the victim each time and the migration succeeded. Without an import, both migrations took under 2 s including Python start-up.
**Impact:** The import loses that batch of up to 300 jobs. The deploy restarts the worker moments later anyway, so the lasting damage is small. If the migration were the victim, the deploy would stop and need a second run.
**Fix:** Commit each migration separately, and bound lock waits. Splitting them gave 0 deadlocks in 3 of 3 runs with the same load. Also deploy outside the import windows: imports start between 22:00 and 23:50 UTC (sweeps follow until about 02:00) and between 10:00 and 11:30 UTC.
```python
context.configure(
    connection=connection,
    target_metadata=target_metadata,
    transaction_per_migration=True,
)
```
Add `SET LOCAL lock_timeout = '10s'` at the start of each migration that alters a live table.

### WR-03: An open job disappears from search when its duplicate group changes its visible row

**Classification:** WARNING
**File:** `backend/ranker/search/retrieval.py:44` and `:150`, used through `checked()` at `:252`
**Issue:** The index holds only rows with `canonical_job_id IS NULL`. If job A is visible and B is its hidden duplicate, only A is in the index. When B becomes the visible row, or A closes and B is promoted, SQL correctly rejects A, but B is not a candidate. The job is then missing completely, although it is open and was in the index a moment before. Before this phase the changed revision sent search to SQL, which found B at once.
**Proof:** Two rows in one group, index warmed, then B made canonical with `recompute_dedupe`. The search returned `[A]` before and `[]` after.
**Impact:** Normally one refresh, about 15 to 60 s plus the build. If builds keep failing it lasts up to `SEARCH_INDEX_MAX_STALE_S` (300 s). The module text accepts a delay for "new or edited" jobs, but not for a job that was already listed. No test covers it.
**Fix:** Load all active rows, and keep a `canonical` mask. Use the mask while the revision matches. When the index is out of date, add the hidden rows of any shortlisted group as candidates; SQL still picks the visible one. Otherwise, document this case beside the others and accept it.

### WR-04: "Load more" can show a job that has been merged into one already shown

**Classification:** WARNING
**File:** `backend/ranker/search/service.py:348`, `backend/ranker/search/sql.py:292`
**Issue:** Later pages are read with `HYDRATE_SQL`, which checks `status = 'active'` but not `canonical_job_id IS NULL`. A cursor lives for 24 hours, so the nightly import or the dedupe sweep can merge jobs between two pages. The user then sees the same job twice.
**Proof:** 45 jobs, page one loaded, then the job at rank 26 merged into the one at rank 3. Page two still returned it. The query is older than this phase. `test_search_cursor.py` covers closed jobs but not merged ones.
**Fix:** Filter merged jobs only on cursor pages, and only when the visible copy is in the same stored list. A plain `canonical_job_id IS NULL` would also drop a job whose new visible copy is not in the list.
```sql
AND (j.canonical_job_id IS NULL OR NOT j.canonical_job_id = ANY(CAST(:ranked AS bigint[])))
```

## Info

### IN-01: Some duplicates may show until the first dedupe sweep

**Classification:** WARNING (lowest priority; reported at info tier)
**File:** `backend/ranker/ingest/hashing.py:36-57`, `backend/ranker/worker/scheduler.py:32`
**Issue:** The key format changed, but `NORMALIZER_VERSION` is still `"1"`, so unchanged rows keep their old key until the sweep at 00:45 UTC. Until then a new listing (new key) cannot join an existing group (old key), and both are shown. Found by reading, not by a test. Nothing is closed or merged wrongly, and the sweep repairs it.
**Fix:** Enqueue one `dedupe_sweep` task right after the deploy.

## Checked and found fine

- **Out-of-date index.** With the index in use, a closed, a merged and a moved job were all absent from page one. `checked()` finds the entry that `warm()` stored: `conn.engine` equals the engine and has the same hash. `_confirmed` uses the time from before the snapshot, so the age is never understated. Failed builds do not renew it.
- **Relaxed filters and set-aside counts** are computed in SQL over the shortlisted rows.
- **Old code on the new schema.** By reading: the widened check and the new columns with defaults do not break the old API or worker.
- **Expiry.** 0015 clears old `expires_at` values, and the sweep fills them from the posting date. A 31-day-old job closed and a 29-day-old one stayed open with a 30-day limit.
- **Dedupe.** The new key is stricter than the old one, so it separates jobs rather than merging more. A second sweep changed nothing.
- **Hacker News.** Off by default. A failed or partial thread closes nothing, and links are built from the comment ID only.
- **Ownership.** Impressions, clicks with a search ID, and stored match reasons all check that the log belongs to the user. Someone else's log gives 404 or is ignored.
- **Account deletion.** `job_impressions` goes with the search logs and the user. The `imp:u:` counter and feedback tasks are deleted too.
- **Privacy.** With both upstreams down, Caddy's error log held no client address, query string or Referer. Uvicorn's access log is off. `private=True` for Haiku sends `data_collection: deny` through OpenRouter.
- **Backup scripts.** By reading: a cut-off dump, a partial upload and a missing complete backup all fail safely.

## Not checked

- `backup.sh` and `restore-drill.sh` were read, not run, and not against GitHub.
- The production `.env` was not read. `private=True` refuses free models, so `OPENROUTER_MODEL` must name a paid one. Otherwise searches that need the model fall back to the rules and are marked degraded.
- Real import data, real locks and memory use on the server.
- Not reviewed in depth: the evaluation modules (`dedupe_report.py`, `diversity_eval.py`, `ranking_eval.py`), the About page, the generated API client, and small presentational components.
- The full test suites were not run as part of this review.

---

_Reviewed: 2026-12-24T06:59:15Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_


## Resolution (orchestrator, 2026-12-24)

| Finding | Outcome |
|---|---|
| WR-01 rollback | Fixed: `SKIP_MIGRATE=1`, tests, runbook. The full test suite of `bec980d` was run on schema 0016: only two tests failed, and both compare the schema itself with a fixed list |
| WR-02 deadlock | Fixed: one transaction per migration, and a 10 s lock timeout. Deploy outside import times |
| WR-03 hidden copy | Accepted and written in `retrieval.py`. It lasts until the next index, normally under a minute |
| WR-04 merged job on a later page | Accepted: 06-05 decided that a list never changes between pages, and `test_changes_between_pages_do_not_move_anything` checks it |
| IN-01 old dedupe keys | Queue one `dedupe_sweep` right after the deploy (06-12) |
