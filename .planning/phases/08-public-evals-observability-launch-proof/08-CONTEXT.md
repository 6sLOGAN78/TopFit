# Phase 8 Context: Public Evals, Observability & Launch Proof

**Gathered:** 2026-12-24. **Status:** Ready for planning.
Written from the roadmap, SPEC sections 12, 13 and 17, the code, and the owner's earlier decisions. The owner was not interviewed. Choices marked (default) are the planner's and the owner can change them.

<domain>
Measure quality, health and real use, and show them honestly: a public `/evals` page, an admin dashboard, Prometheus and Grafana on the production server, and launch evidence. No new job-seeker feature, no ranking change, no model change.
</domain>

<decisions>
## Measuring quality
- **D-01:** Published results live in git, in `web/src/content/eval-runs.json`, keyed by git SHA. `/evals` is a static page built from that file. No `eval_runs` table (differs from the SPEC schema): results are produced on a laptop, reviewed in a diff, and need no production write path. (default)
- **D-02:** Published numbers come only from report files. A result from a tree with uncommitted changes in `backend/` or `evals/data/` is refused. A missed target is shown as missed and a missing result as "not measured".
- **D-03:** Ranking set grows from 13 to at least 33 personas so that at least 30 have grades. The frozen snapshot and ranking weights do not change. The CI baseline is measured again on the larger set, and the old 12-persona number is kept beside it.
- **D-04:** The owner accepted AI grades for ranking (EVAL-02). Do not ask for a human review of ranking grades again. Label them as AI grades.
- **D-05:** Agent scenarios grow from 14 to 26, filling the categories SPEC 12.5 lists and we lack.
- **D-06:** Resume eval uses 16 made-up resumes with gold labels, 4 of them also as PDFs. No real person's resume. Skills F1 uses canonical skill names; years count as right within 1 year; seniority is exact.
- **D-07:** Judge calibration needs the owner's own ratings, as the roadmap says. AI ratings never count as human. The rating form must be quick (one page, under 30 minutes) and refuses an incomplete set or one answer repeated for everything. If the owner declines, `/evals` says "not calibrated" and EVAL-07 stays open. Nothing else waits for it.
- **D-08:** Paid eval runs in this phase cost at most USD 0.60 in total. OpenRouter had USD 1.19 left on 2026-12-24, there will be no top-up, and the live chat uses the same credit. Check the balance before each paid run and stop if less than USD 0.55 would remain.

## Online metrics and admin
- **D-09:** `users.role` is `user`, `admin` or `tester`. It is set only by the CLI on the server for an existing user ID or email. Never by an email list, because emails are not verified. Merging a guest never raises a role.
- **D-10:** Admin and tester activity is left out of all online metrics and the launch count.
- **D-11:** A real user is a `user` row with at least one impression or interaction since the launch date. Only a browser records those, so smoke scripts and uptime checks do not count. Searches alone do not count.
- **D-12:** Rates always show their counts. With fewer than 20 impressions the dashboard says "Not enough data yet" instead of a percentage.
- **D-13:** The dashboard shows totals only: no emails, user IDs, queries or resume text.

## Health
- **D-14:** API and worker each count in memory and serve metrics inside the Docker network. Job-index gauges are read from Postgres. Labels never hold a raw path, user, query or error text.
- **D-15:** Prometheus, Grafana and node-exporter run on the production server with hard memory limits totalling at most 480 MB and 15 days or 512 MB of history. No cAdvisor and no Docker socket in a container: a one-minute cron script reads container memory for node-exporter.
- **D-16:** Grafana is at `/grafana` with a login, no sign-up and no anonymous access. `deploy.sh` generates the admin password on the server and never prints it.
- **D-17:** Alert rules show in Prometheus and Grafana. Outage emails stay with UptimeRobot and errors with Sentry, so no mail server is added. (default)
- **D-18:** A monitoring failure must never take down the site: Caddy, API and web do not depend on it.

## Launch
- **D-19:** Everything that needs the owner is in the last plan: rating, deploy approval, approving the video, sharing.
- **D-20:** The demo video is a silent screen recording of the live site with captions, about 2 minutes, recorded by script. (default)
- **D-21:** LNCH-02 is counted from the day the owner shares the link. The phase may finish with LNCH-02 open. Never create users or clicks to reach it.
- **D-22:** LNCH-03's ADR part is already met (0000 to 0007). Add 0008 for monitoring and measurement.

## Deferred
Alert messages to chat apps, tracing, log search, an `eval_runs` table, public online metrics, nightly paid evals, the OPS-09 load test (owner skipped it).
</decisions>

<canonical_refs>
- `SPEC.md` 12 (evals and targets), 13 (`GET /admin/stats`), 17 phase 10
- `docs/decisions/0000-hosting-and-memory.md`, `docs/operations/monitoring.md`, `docs/operations/retention.md`
- `docs/evals/ranking.md`, `docs/evals/agent.md`, `docs/privacy-evidence.md`
- `deploy/compose.prod.yaml`, `deploy/Caddyfile`, `deploy/deploy.sh`, `.github/workflows/ci.yml`
</canonical_refs>
