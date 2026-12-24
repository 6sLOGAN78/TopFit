# ADR 0008: Monitoring and published measurements

Status: accepted (Phase 8, plans 03 and 05). Date: 2026-12-24.

## Context

The site runs on one small server together with Postgres. Until now it had Sentry for errors and UptimeRobot for outages. Nothing showed how fast or busy the site was, how much memory was left, or how much of the AI budget was spent. Evaluation results were text in documents, without the exact code they belonged to.

## Decision

1. **Prometheus, Grafana and node-exporter run on the same server.** The owner asked for them, and they cost nothing. Limits: 192, 256 and 32 MB, 480 MB together. History is kept for 15 days or 512 MB.
2. **Only Grafana can be reached from outside**, at `/grafana/`, behind its own login. It does not start without a password. Prometheus and `/metrics` stay inside the Docker network.
3. **No cAdvisor.** It needs broad access to the host and more memory than everything it would measure here. A 30-line script reads each container's memory from the kernel once a minute.
4. **Alerts are shown in Grafana but send nothing.** Sentry and UptimeRobot already send email. A third sender would repeat them.
5. **Counters live in the memory of each process.** The API has one worker process, so no shared store is needed. Counters return to zero after a deploy, and Prometheus handles that.
6. **Monitoring never blocks a deploy.** If it fails to start, the deploy prints a warning and the site is live. It can be switched off with one command.
7. **Evaluation results are JSON files in git.** Each names the commit, the date and whether the code had uncommitted changes. The public page is built from these files, so a number cannot change without a commit.

## Measured memory

On the owner's computer with the production Compose file, 1,692 jobs and light search traffic, ten minutes after Grafana started (2026-12-24):

| Container | In use | Limit |
|---|---|---|
| Grafana | 185 MB | 256 MB |
| Prometheus | 32 MB | 192 MB |
| node-exporter | 9 MB | 32 MB |
| **Monitoring together** | **226 MB** | **480 MB** |
| API | 331 MB | 1 GB |
| Web | 97 MB | none |
| Postgres | 82 MB | none |
| Worker, idle | 58 MB | 1.5 GB |
| Caddy | 22 MB | none |

The server itself has not been measured with monitoring yet. That is part of the Phase 8 deploy.

## Consequences

- If the server runs short of memory, monitoring is the first thing to switch off. See [the monitoring guide](../operations/monitoring.md#switch-monitoring-off).
- A slow leak of more than 15 days cannot be seen.
- If the API ever gets a second worker process, the counters need Prometheus's multi-process mode first.
