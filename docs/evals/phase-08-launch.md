# Phase 8 launch: live evidence

Status: **not deployed yet.** The checks before the deploy are running.

This deploy changes: database migration 0018 (a role for each user), three new services (Prometheus, Grafana, node-exporter), one line in the server's crontab, and a new file `grafana.env` with a random password. To go back, run on the server, in `/srv/ranker`: `SKIP_MIGRATE=1 IMAGE_TAG=sha-f200a3a ./deploy.sh`.
