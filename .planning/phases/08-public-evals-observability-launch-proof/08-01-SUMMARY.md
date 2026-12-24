# 08-01 Summary: service metrics

**Done 2026-12-24.** Requirement: OPS-06 (in code; live after 08-10).

- `ranker/metrics.py` holds every metric. The API serves them at `/metrics`, the worker on `WORKER_METRICS_PORT` (0 = off).
- Requests, searches, LLM calls and imports are counted in memory where they happen. Job, task and budget gauges come from Postgres, kept 30 seconds.
- Route labels are templates with `/api` in front. Labels never hold a path, user, query, error text or a model name reported by a provider.
- `launch_date` setting added for 08-02.

**Beyond the plan**
- A call for a session that no longer exists, or a chat model that is not allowed, also counts as `refused`.
- `urllib3` 2.8.0 to 2.8.1 (security fix, found by Semgrep Guardian; not caused by this plan).

**Not counted:** runs that died with their process (`reap_abandoned_runs`), imports started from the command line, and later pages of a search (they do not rank again).
