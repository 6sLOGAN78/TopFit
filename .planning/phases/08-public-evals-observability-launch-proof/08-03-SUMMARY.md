# 08-03 Summary: Prometheus and Grafana

**Done 2026-12-24, not deployed.** Requirement: OPS-07. No paid calls.

- Prometheus, Grafana and node-exporter run next to the app: 226 MB in use after ten minutes, 480 MB at most.
- Two dashboards (service; AI and jobs) and six alerts that are shown but send nothing.
- Only Grafana can be reached from outside, with a login. `/metrics` and Prometheus stay inside.
- The deploy makes the password, and a monitoring failure is a warning, never a failed deploy.

**Proved on a local copy of the production setup:** Grafana does not start with a missing or empty password; it refuses anonymous users and `admin/admin`; both dashboards show data; the documented password reset works; search and the site answer with monitoring stopped.

**Not proved:** the same on the real server (08-10, after the owner approves the deploy).

**Deviations**
- Containers are recreated on deploy instead of restarted, because a changed mounted file is not seen after a restart.
- Container memory leaves out file cache, as `docker stats` does. Otherwise Postgres always looks full.
- Import counters start at 0 for each source, so the first failure after a deploy is seen.
