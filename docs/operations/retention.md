# Data retention

How long each table keeps its rows, and how large the search logs may grow (OPS-08). `/privacy` quotes this page, so change both together.

## Daily cleanup

`prune_search_state` in `backend/ranker/worker/scheduler.py` runs every day at 02:00 UTC, in the worker. Rows are therefore deleted up to a day after the period below. If the worker is down, nothing is deleted until it runs again.

| Rows | Deleted after |
|---|---|
| `search_logs` | 90 days, or earlier when all logs together pass 1 GiB ([size guard](#size-guard)) |
| `job_impressions` | With their search log |
| `interactions`: opened jobs (`click`, `apply_click`) | 90 days |
| `tasks` that are finished (`done`, `dead`) | 30 days. Waiting and running tasks are never deleted |
| `rate_limit_counters` | 2 days |

## Everything else

"Delete my data" means the button that erases a guest at once (`services/erasure.py`).

| Table | Holds | Kept |
|---|---|---|
| `users`, `user_profiles` | Guest ID, profile, preferences, resume text, feedback vector | Until "Delete my data". The resume text alone can be deleted on its own. The uploaded file is never stored |
| `sessions` | Session ID and CSRF token | Stops working after 30 days. **The row stays** until "Delete my data" |
| `interactions`: `save`, `unsave`, `skip`, `unskip`, thumbs | Saves, skips, their undo, and thumbs | Until "Delete my data". Undoing a save or skip adds a row and removes the job from `job_state` |
| `job_state` | Jobs that are saved or skipped now | Until the user undoes it, or "Delete my data" |
| `conversations`, `messages` | Chat | Until "Delete my data". The API can delete one conversation, but the site has no button for it |
| `user_memories`, `memory_effects`, `memory_source_guards` | What the chat remembered | Until the user deletes the memory, or "Delete my data". A guard, a key without the text, stays so that a deleted memory is not learned again |
| `rerank_cache` | A relevance score from 0 to 3 for a user and job | Not used after 7 days. **The row stays** until "Delete my data" |
| `llm_calls` | User ID, purpose, model, tokens, cost, error type. No text | Until "Delete my data". Only the cost is then added to `llm_monthly_spend` |
| `llm_monthly_spend` | Cost per month, no user | Always |
| `llm_enrichment_cache` | Model answers about jobs, HN comments and search words, under a hash. No user ID and no original search text | Always. **"Delete my data" does not remove it**, because it holds no owner |
| `jobs`, `companies`, `ingest_runs`, `source_boards`, `search_generation` | Public job data and ingest records | Always. A closed job is marked, not deleted |

Outside the database:

| Data | Kept |
|---|---|
| Off-site backups, encrypted | 30 days, but the newest complete one is always kept ([runbook](../runbook.md#backups)). Deleted data stays in the backups for that long |
| A copy downloaded for a restore drill | Until the backup is 31 days old |
| Container logs on the server | The newest 50 MB per container, by size and not by age |
| Cookies in the browser (`rk_session`, `rk_gid`) | 30 days |

### Known gap: guests who never come back

A guest session cannot be renewed. After 30 days, or when the cookie is lost, nobody can open that guest's data or press "Delete my data", **but the profile, resume text, saves and chat stay in the database without a limit**. Search logs and opened jobs still go after 90 days. No code deletes inactive guests today. Until it does, `/privacy` must say so.

## Search log size

### Measured

Measured on 2026-12-24 with `ranker logs-report`: rows written by the real search, with the real embedding model, over `bench/queries.txt` and synthetic jobs. No LLM. The large samples are the logs that the [load test](../evals/load-test.md) left behind.

| Sample | Search | Rows | Stored bytes per row, mean | p95 | Bytes per row on disk, with TOAST and indexes |
|---|---|---:|---:|---:|---:|
| First, 3,000 jobs | Guest | 200 | 2,426 | 2,584 | 3,154 |
| | Personal | 200 | 11,439 | 13,010 | 12,616 |
| **Large, 3,000 jobs** | Guest | 12,258 | 2,424 | 2,599 | **2,949** |
| | Personal | 6,259 | 11,326 | 13,112 | **11,851** |
| Large, 46,000 jobs | Guest | 7,805 | 2,417 | 2,541 | 3,080 |
| | Personal | 4,487 | 8,629 | 10,124 | 9,292 |

A personal row is about four times as large because it stores the score and reasons of every ranked job. A guest row stores only the first page. Small tables look larger per row because of free space in their files.

A seen job (`job_impressions`) takes 78 bytes, or 151 on disk. A page of 20 jobs adds at most 3 KB per search.

### Projection

With the large sample at 3,000 jobs, about the size of production:

| 90 days of | Guest rows only | Personal rows only | Budget |
|---|---:|---:|---:|
| 1,000 searches a day | 0.25 GiB | 0.99 GiB | 1 GiB |
| One address at its limit of 300 an hour (7,200 a day) | 1.78 GiB | **7.15 GiB** | 5 GiB |

Assumptions:

- Real jobs and queries have sizes like the synthetic ones. Check with `ranker logs-report` on production.
- "Personal rows only" is the worst case. Real traffic is a mix and will be smaller.
- Seen jobs are not in these numbers. If all 20 jobs of every search were seen, they would add up to 0.25 GiB at 1,000 searches a day.

### Decision

The rule was written before the measurement: add a size guard only if 90 days of logs pass 1 GiB at 1,000 searches a day, or 5 GiB for one address at its limit.

**One address that only makes personal searches passes the second limit in every sample** (5.6 to 7.6 GiB), **so there is a guard.** Normal use is on the edge of the first limit: 0.99 GiB in the large sample and 1.06 in the first one, and only if every search were personal. Guest searches pass neither.

### Size guard

After the 90-day cleanup, the same daily job adds up the size of all search logs. If they pass **1 GiB**, it deletes the oldest until the rest fit.

- **It never deletes a log younger than 7 days.** "Load more" uses the log for 24 hours. After that, a week keeps the match reasons and seen jobs of recent searches.
- If the last 7 days alone pass 1 GiB, it stops there and logs the warning `search_logs_over_budget`. One address at its limit reaches about 0.6 GiB in 7 days, so this needs several of them. Then lower the limits or enlarge the disk.
- It counts the rows that exist, not the size of the files. Its estimate was 3 to 6% above the real size on disk in the large samples, so it acts slightly early. **A delete does not shrink the files.** Postgres reuses the free space for new logs. A guard that read the file size would delete more every day, until only 7 days were left. To give space back to the server, run `VACUUM FULL search_logs`, which blocks searches while it runs.

### What a user loses when a log is deleted

| Lost | Still works |
|---|---|
| "Load more" on that search. This has already ended after 24 hours | A new search |
| The match reasons on a job page opened from that search. The page shows a score against the current profile instead, without the parts that need the search | The job page itself |
| Saving or skipping from a tab that has been open since before the deletion: the request is refused until the search is run again | Everything already saved or skipped, and the feedback learned from it |

## Check it

```bash
docker compose -f compose.prod.yaml exec -T api python -m ranker.cli logs-report --per-day 1000 | tail -n1
```

It only reads. `projection.*.bytes_per_row` is the size on disk of one row, and `guard_needed` applies the rule above. The number is too high when the table has few rows or has just been pruned, because free space counts too.
