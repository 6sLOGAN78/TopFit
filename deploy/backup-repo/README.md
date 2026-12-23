# Private backup repository

This folder is the source for a **separate, private** GitHub repository that holds Ranker's encrypted backups. Never put backups in the public code repository.

Each backup is one release tagged `backup-<UTC time>` with three files:

| File | Content |
|---|---|
| `db.dump.age` | PostgreSQL dump (custom format), encrypted |
| `session-secret.age` | The `SESSION_SECRET` line of the server's `.env`, encrypted |
| `manifest.json` | Time, database revision, server version, three row counts, sizes and checksums. Not encrypted, no personal data |

Only the owner's private age key opens the encrypted files. It is not on the server and not on GitHub.

## Setup

1. Create a **private** repository **with a README**. GitHub refuses releases in a repository that has no commit.
2. Add `retention.yml` as `.github/workflows/retention.yml` on the default branch. Commit it from your own account: GitHub emails a failed scheduled run to the person who last changed the schedule. In your GitHub notification settings, keep email for failed workflows on.
3. After the first backup, run the workflow once by hand (Actions, retention, Run workflow). It must pass.

## Retention

The workflow runs every day at 09:17 UTC with its own token, so it does not need the server.

- It deletes `backup-*` releases older than 30 days, including unfinished drafts. Other releases are never touched.
- It **always keeps the newest complete backup**, even when that one is older than 30 days. If backups stop, it is kept until the service is restored or shut down for good. The privacy page says the same.
- It fails when the newest complete backup is more than 36 hours old. One missed night is enough. The reasons and fixes are in `docs/runbook.md` in the main repository.

A release counts as complete only when it is published and all three files finished uploading. If no complete backup exists, nothing is deleted and the run fails.

`deploy/backup.sh` applies the same deletion rule after each backup.
