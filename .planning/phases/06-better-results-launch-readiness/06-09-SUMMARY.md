---
phase: 06-better-results-launch-readiness
plan: "09"
subsystem: operations
tags: [backup, restore, age, runbook, ci]
requires: ["06-08"]
provides:
  - "deploy/backup.sh: nightly encrypted backup to a private GitHub repository"
  - "deploy/backup-repo/retention.yml: 30-day pruning and a 36 h freshness alert that work without the server"
  - "deploy/restore-drill.sh: proves a backup restores into a working app"
  - "docs/runbook.md"
affects: ["06-11", "06-12"]
key-files:
  created:
    - deploy/backup.sh
    - deploy/restore-drill.sh
    - deploy/backup.env.example
    - deploy/backup-repo/retention.yml
    - deploy/backup-repo/README.md
    - docs/runbook.md
    - backend/tests/test_backup_scripts.py
  modified: [deploy/bootstrap.sh, .github/workflows/ci.yml, Makefile, .gitignore]
key-decisions:
  - "pg_restore reads the dump back while it is made, because the server cannot check it later"
  - "A backup's age is GitHub's published_at. created_at is the date of the tagged commit"
  - "With no complete backup listed, pruning deletes nothing and fails"
  - "The drill treats the backup as hostile: one validated manifest, no network, no superuser"
requirements-completed: []
completed: 2026-12-23
---

# Phase 6 Plan 09: Encrypted Backups Summary

**A nightly age-encrypted dump goes to private GitHub releases, and a drill script restores one into a running app. Rehearsed on synthetic data only: no real backup exists yet.**

OPS-07 stays open until the real backup and drill in 06-12.

## Commits

| Commit | Content |
|---|---|
| 12b8c00 | Checkpoint of the scripts and tests |
| a49f538 | Backup, retention, confined drill, CI rehearsal job |
| a1825e2 | Fix to one test pattern |
| f57e43b | Exactly one manifest document |
| 4434af4 | Runbook |

## Measured

Synthetic data, throwaway key, stub GitHub, on the development machine (not the 2-vCPU VM).

| | 1,500 jobs | 20,050 jobs, 500 users, 40,000 searches |
|---|---|---|
| Database | - | 607 MB |
| Encrypted dump | 2.7 MiB | 104 MiB |
| Backup | 5 to 7 s | 18 s |
| Drill | 16 to 17 s | 40 s (restore 27 s, app ready 6 s) |

**Memory during the large backup:** 164 MiB at peak for everything on the host side, almost all of it the `docker compose exec` clients (about 30 MiB per process). pg_dump used 8 MiB and pg_restore 9 MiB in the db container. `age` peaked at 5 MiB. Shared pages are counted more than once, so the real total is lower. Uploads are streamed. pg_dump and the check run with `nice`.

## Checks

| Check | Result |
|---|---|
| Plan verify commands, both tasks | Pass |
| `make backup-test` | 71 passed, none skipped, with the full rehearsal |
| ruff, format, pyright | Clean |
| Full backend suite | 120 of 120 files, all 17 exit codes 0; 8 skips, 7 of them the drill tests that need the api image |
| Runbook commands for a same-host restore, `SESSION_SECRET` and the four queries | Run by hand against a local compose stack (without SSH); counts and secret came back |

Failure cases covered by tests: pg_dump failing while `age` succeeds, `age` failing early or late, the read-back check failing, a dump over 1.9 GiB, too little disk, truncated, damaged and unfinished uploads, a failed publish, GitHub unreachable, SIGTERM, two runs at once, an unreadable or wrong configuration, and pruning when the newest complete backup is old or missing. For the drill: a damaged dump, a cut-off dump with a matching checksum, the wrong key, and wrong revision or counts.

## Security review

| Point | Outcome |
|---|---|
| 1. HIGH: manifest values reach bash arithmetic | **Confirmed.** A test ran a command through each of the three row counts. Every field that is used is now checked against a strict pattern before a container starts |
| 1b. Bypass: `jq -e` judges only the last document | **Confirmed.** A hostile document followed by a valid one passed the check. In my attempts it did not get as far as running a command. The file must now hold exactly one document. The checked fields are written to a new file, and only that file is read. Counts are checked again right before the arithmetic, in base 10. Tests: hostile then valid, valid then hostile, valid twice, list, empty, blank, repeated keys |
| 1c. Other readers of a manifest | None. `backup.sh` only writes it, and `retention.yml` only looks at its name and size. `backup.sh` now also checks the database size and release id that it reads |
| 2. MEDIUM: checksums do not show tampering | Stated in the script header and the runbook. The drill's containers have no internet, no published port, no host folder, no capabilities and `no-new-privileges`. A plain `--internal` network still let a container reach services on the host, so the network also uses Docker's isolated gateway mode. The dump is restored as an ordinary role: `vector` is the only extension that needs a superuser, so it is created first. A real restore still runs as the superuser `ranker` |
| 3. MEDIUM: the server's token can delete backups | No code change. The runbook states the risk and says to revoke the token first. The owner decides in 06-12, item 11 |
| 4. MEDIUM: rehearsal ran next to registry credentials | Moved to its own job `backup-rehearsal` with `contents: read` and no login. `images` needs it, so a failure blocks the push and the deploy. No existing `if` changed |

## For 06-12

Changes to that plan's steps:

1. **The private repository needs a first commit (a README) before the first backup.** GitHub refuses releases in an empty repository.
2. `retention.yml` must be committed from the owner's account, with email for failed workflows turned on, or the alert reaches nobody.
3. The drill needs Docker 28 or newer, and `age` on the owner's computer. `age` is not installed on this one.
4. The release's row counts, sizes and time are readable to anyone with access to the private repository.

## Deviations from Plan

1. **[Rule 2] The dump is read back by pg_restore as it is made.** Exit codes alone would not show a stream cut off between Docker and `age`.
2. **[Rule 2] `.gitignore`** covers `backup.env` and backup key files.
3. **The app port is not published.** The plan said 127.0.0.1; the drill now asks the app from inside its container, which allows a network without internet access.
4. **`cron` and `age` are always installed by bootstrap.sh.** Only the cron entry depends on `backup.env`.
5. **The scripts were written before their tests**, so there is no separate failing-test commit for Task 1. The manifest fixes were test-first.
6. **The full rehearsal does not run in the plain test suite**, because it needs the api image. Without the image those tests skip with a reason, and CI's `backup-rehearsal` job always sets it.

## Issues Encountered

A reboot stopped the first rehearsal, and its database container came back, because the copied compose file said `restart: unless-stopped`. Cleanup runs only when pytest exits normally. The test's copy now says `restart: "no"`, so a reboot leaves a stopped container instead of a running one. The leftover container, network and volume, and a second small test container with its volume, were removed.

## Not proven

- Nothing has run against real GitHub: the token's permissions, the digest field, the release limits and the alert email are taken from the documentation or assumed.
- The new CI job and `retention.yml` have not run on GitHub. `retention.yml`'s script ran against the stub.
- Production's dump size, and the time and memory on the VM.
- The move to a new host was not rehearsed as a whole. `bootstrap.sh` was tested only for its cron block, in an ubuntu:24.04 container.
- `gh release download` in the drill's tag mode was not run.
- Whether a guest's old cookie works after a restore was not tested directly. The drill only starts the app with the restored `SESSION_SECRET`.

## Known Stubs

None.

## Self-Check: PASSED

All listed files and commits exist.
