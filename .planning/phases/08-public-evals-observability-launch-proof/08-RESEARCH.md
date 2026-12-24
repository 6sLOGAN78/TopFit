# Phase 8 Research

**Researched:** 2026-12-24, from the code, the live server (read-only) and image registries. **Confidence:** high unless marked.

## What exists
| Area | Today | Gap |
|---|---|---|
| Metrics | none; `RequestLogMiddleware` logs status and duration | `/metrics` in API and worker |
| Admin | `require_admin` (token) guards `POST /api/admin/ingest/{source}` | role, stats endpoint, page |
| Online metrics | `CTR_AT_10_SQL` in `services/impressions.py`, whole history | time windows, other three metrics |
| Ranking eval | 13 personas, 12 graded, 243 pairs, nDCG@10 gate 0.5781 | 30 graded |
| Agent eval | 14 scenarios, `SCENARIO_COUNT = 14`, judge-v1 | 26, saved transcripts |
| Resume eval | none | all |
| Calibration | `weighted_kappa` in `evals/metrics.py` | form, report |
| ADRs | 0000 to 0007 | 0008 |

## Server room (measured 2026-12-24)
- 3,905 MB RAM, about 2,200 available when idle. The worker reaches about 1 GB during imports. Disk: 15 GB free.
- Container memory now: api 411 MB, db 351, web 106, worker 99, caddy 48.
- Limits: Prometheus 192 MB, Grafana 256 MB, node-exporter 32 MB = 480 MB. In the worst case (import plus all limits) about 700 MB stays free, plus 2 GB swap.
- The host uses cgroup v2. The `deploy` user can read `/sys/fs/cgroup/system.slice/docker-<id>.scope/memory.current` (checked), which is why no cAdvisor is needed.

## Versions (tags checked in the registry)
`prom/prometheus:v3.13.7`, `grafana/grafana:13.4.1`, `prom/node-exporter:v1.13.1`, `prometheus-client` 0.27.0. Medium confidence: Grafana 13 staying under 256 MB must be measured before deploy.

## Traps
1. `llm_calls` rows are deleted when a user erases their data. A counter read from that table would fall, Prometheus would take it as a restart, and totals would jump. So LLM counters live in memory, in `LLMGateway`.
2. The LLM gateway runs in both API and worker. Both must be scraped. Ingestion runs in the worker process itself, with no subprocess, so in-memory counters work.
3. `Caddyfile` sends only `/api` and `/api/*` to the API, so `/metrics` at the root is not public. A test must keep it that way.
4. `llm_calls.latency_ms` and chat requests last as long as the stream. Keep `/api/chat` out of the general latency panels.
5. Compose does not restart a container when a bind-mounted file changes. `deploy.sh` must restart Prometheus and Grafana.
6. `deploy.sh` runs `up --wait`: a monitoring container that keeps crashing would fail the deploy after the site is already updated. Test the exact images and config locally first.
7. CI copies named files with `scp`. The new `deploy/monitoring/` folder must be added there.
8. `search_logs` are kept at most 90 days and can go earlier by size, and impressions leave with them. Windows must be 28 days or shorter.
9. The CI gate checks `judgments_sha256` in `evals/baseline.json`, so new grades and the baseline must land in one commit.
10. `EvalReport` keeps no conversation text, so the judge's input must be saved for the owner to rate the same thing. Scenarios use made-up jobs, so this is safe to commit.
11. `test_readme_launch.py` ties README numbers to reports. Update both together.
12. The other session is editing region code. Start execution only when `git status` shows no backend changes.

## Cost of paid runs
| Run | Basis | Estimate |
|---|---|---|
| Grade about 500 new pairs (Haiku) | 243 pairs cost 0.048 | 0.10 |
| Resume eval, 20 parses (Haiku) | about 0.001 each | 0.02 |
| 26 scenarios with judge (Sonnet) | 14 scenarios cost 0.10 to 0.20 | 0.20 to 0.37 |
| **Total** | cap 0.60 | **0.32 to 0.49** |

What remains, about USD 0.70, covers very roughly 80 to 100 chat replies. Twenty real users could use that up. Chat then stops and search keeps working (degraded mode).

## Definitions
All over a window of 7 or 28 days, role `user` only. A pair is one (search, job).
- CTR@10: opened pairs in the top 10 / pairs seen in the top 10
- Save rate: saved pairs / seen pairs. Skip rate: skipped pairs / seen pairs. Only actions with a `search_log_id`.
- Searches per session: `search_logs` with surface `search`, grouped per user, new session after 30 minutes without a search
- Judge agreement: share of (conversation, question) scores within 1 point, plus exact share and quadratic kappa. Target 80% within 1.
