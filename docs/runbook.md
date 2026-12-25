# Runbook

What to do when something breaks, and how to back up, restore and move Ranker. Error tracking, the uptime check and restarting a service are in [operations/monitoring.md](operations/monitoring.md).

Commands marked **server** run as `deploy` in `/srv/ranker`. Commands marked **your computer** run in a checkout of this repository.

| Situation | Section |
|---|---|
| An email says the `retention` workflow failed | [Backups stopped](#backups-stopped) |
| Data is lost or wrong, the server is fine | [Restore on the same host](#restore-on-the-same-host) |
| The server is gone, or the Azure credit is ending | [Move to a new host outside Azure](#move-to-a-new-host-outside-azure) |
| Someone may have broken into the server | [Compromised server](#compromised-server) |
| No new jobs, no chat, few results | [Service problems](#service-problems) |

## Backups

| | |
|---|---|
| What | The whole database and `SESSION_SECRET`, encrypted with [age](https://github.com/FiloSottile/age). **No other secret is backed up** |
| When | Every day at 20:30 UTC (02:00 IST), before the nightly ingest |
| Where | Releases tagged `backup-<UTC time>` in a private GitHub repository, not on Azure |
| Kept | 30 days. The **newest complete** backup is always kept, even when it is older |
| Who can read them | Only the holder of the private age key. The server has only the public key |
| Log | `/srv/ranker/backup.log`, one `backup ok` or `backup FAILED ... step=` line per run |
| Alert | The `retention` workflow in the private repository fails when the newest complete backup is over 36 hours old, and GitHub emails the owner. It works without the server |

**Worst case: everything since the last backup is lost, up to 24 hours.** If the last nightly run failed, up to 48 hours.

**If the age key is lost, every backup is lost.** Nobody can open them. Keep the key in a password manager and in one other safe place.

A backup that was uploaded only in part stays an unpublished draft. It never counts as complete, and `backup.sh` deletes it.

### First setup

1. **Your computer:** `age-keygen -o ranker-backup.key`. Store the file in two safe places. The line that starts with `age1` is the public key.
2. Create the private repository and its workflow as described in [deploy/backup-repo/README.md](../deploy/backup-repo/README.md). It needs a first commit before the first backup.
3. Create a fine-grained GitHub token for **that repository only**, with **Contents: read and write**. Note the expiry date.
4. **Server, with sudo:** `apt-get install -y age`.
5. **Server:** create `/srv/ranker/backup.env` from `deploy/backup.env.example`, then `chmod 600 backup.env`.
6. **Server:** run `./backup.sh`. It must print `backup ok`.
7. **Server:** add the daily job. Running this twice does not add it twice.

   ```bash
   { crontab -l 2>/dev/null | grep -v 'backup\.sh'
     echo '30 20 * * * cd /srv/ranker && timeout 2h ./backup.sh >> backup.log 2>&1'
   } | crontab -
   ```

   `bootstrap.sh` does the same when `backup.env` already exists.
8. Do a [restore drill](#restore-drill). A backup counts only after it has been restored.

### Backups stopped

1. **Server:** read the last lines of `backup.log` and find `step=`.

   | Step | Usual cause |
   |---|---|
   | no new line at all | The server is off, or the entry is missing from `crontab -l` |
   | `config` | `backup.env` is missing, incomplete or readable by others |
   | `database` | The `db` container is down, or the disk is too full |
   | `dump` | PostgreSQL error, `age` is missing, or the encrypted dump is over 1.9 GiB. GitHub refuses files of 2 GiB, so a larger database needs another store |
   | `upload` with HTTP 401 or 403 | The token expired or lost its permission |
   | `upload` with HTTP 422 | The repository has no commit yet |
   | `verify` | A file arrived incomplete. Run it again |
   | `prune` | The new backup is safe, but old ones were not deleted. The workflow deletes them too |

2. Fix it and run `./backup.sh` by hand.
3. In the private repository, run the `retention` workflow by hand. It must pass.

Until then the newest complete backup is kept, however old it gets.

### Renew the token

GitHub emails you before a token expires. Create a new one with the same settings, replace `BACKUP_TOKEN` in `backup.env`, run `./backup.sh`, then delete the old token.

## Restore drill

This proves that a backup works. It needs Docker 28 or newer, `age`, `jq` and about 5 GB of free disk, and it refuses to run on the production server. **Your computer:**

```bash
gh release list -R <owner>/<backup repo>
deploy/restore-drill.sh --backup <tag> --repo <owner>/<backup repo> \
  --image ghcr.io/6slogan78/ranker-api:<IMAGE_TAG that production runs> \
  --identity <path of the key file>
```

It checks the checksums, decrypts, restores into a new throwaway database, compares the revision and the row counts with the manifest, starts the app and runs one search. Then it removes the restored copy. `DRILL PASSED` is the only good result.

The app never calls a language model during the drill. The database and the app run on a network that reaches neither the internet nor your computer, without extra privileges, and the dump is restored by a role that is not a superuser.

**The drill finds damage, not tampering.** The checksums come from the same place as the dump, and anyone with the public key can encrypt a file. Someone who controls the server or its token can publish a false backup with matching checksums. If you suspect that, follow [Compromised server](#compromised-server).

The downloaded copy stays encrypted in a folder named after the tag. **Delete it before the backup is 31 days old**, because it can contain data that people have deleted since, and `/privacy` promises that backups are gone by then.

## Restore

Always restore the **newest complete** backup, unless that one contains the damage. Decrypt on your computer and send the result over SSH, so that the private key never reaches a server.

### After any restore

A restore goes back in time. **Whatever people deleted since that backup is there again**, including whole accounts, and whatever they added since is gone. Tell them on the site:

> We restored Ranker from a backup made on <date and time>. Anything you added after that is lost. If you deleted something after that, please delete it again.

If you know of a deletion made since the backup, for example from an email, repeat it yourself.

### Restore on the same host

1. **Server:** stop everything that writes, then set the damaged database aside instead of deleting it.

   ```bash
   docker compose -f compose.prod.yaml stop api worker
   docker compose -f compose.prod.yaml exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres \
     -c "ALTER DATABASE ranker RENAME TO ranker_damaged" -c "CREATE DATABASE ranker"'
   ```

   The disk must have room for both copies.
2. **Your computer:** download the backup and check it.

   ```bash
   gh release download <tag> -R <owner>/<backup repo> -D <tag>
   jq -r '.files | to_entries[] | "\(.value.sha256)  \(.key)"' <tag>/manifest.json | (cd <tag> && sha256sum -c)
   ```

3. **Your computer:** restore. It stops at the first error.

   ```bash
   set -o pipefail
   age -d -i <key file> <tag>/db.dump.age | ssh deploy@<host> \
     "cd /srv/ranker && docker compose -f compose.prod.yaml exec -T db pg_restore --exit-on-error --no-owner -U ranker -d ranker" \
     && echo RESTORED
   ```

   Go on only if it prints `RESTORED`. After an error, drop and create `ranker` again before the next try.
4. **Server:** refresh the statistics and start the app. `deploy.sh` also applies any newer migration.

   ```bash
   docker compose -f compose.prod.yaml exec -T db psql -U ranker -d ranker -c ANALYZE
   IMAGE_TAG=$(grep '^IMAGE_TAG=' .env | cut -d= -f2) ./deploy.sh
   ```

5. **Your computer:** `make smoke PUBLIC_HOSTNAME=topfit.duckdns.org`.
6. When the site is right, remove the old copy, which still holds user data. **Server:** `docker compose -f compose.prod.yaml exec -T db psql -U ranker -d ranker -c "DROP DATABASE ranker_damaged"`.

`SESSION_SECRET` is still in `.env`, so leave it alone.

### Move to a new host outside Azure

Works on any Ubuntu 24.04 VM with 4 GB of RAM and ports 22, 80 and 443 open. If the old server still runs, stop its `api` and `worker`, run `./backup.sh` there one last time, and remove its cron entry, so nothing is lost.

1. **Your computer:** prepare the machine. This installs Docker, the firewall, `age` and the `deploy` user, and writes a new `.env`.

   ```bash
   ssh <admin>@<new host> "sudo bash -s -- --deploy-pubkey '$(cat ~/.ssh/ranker_deploy.pub)' --hostname topfit.duckdns.org --email <email>" < deploy/bootstrap.sh
   scp deploy/{compose.prod.yaml,Caddyfile,deploy.sh,smoke.sh,measure-memory.sh,backup.sh} deploy@<new host>:/srv/ranker/
   ```

2. **Your computer:** put the old `SESSION_SECRET` in place. Without it every guest loses access to their data for good.

   ```bash
   set -o pipefail
   age -d -i <key file> <tag>/session-secret.age | ssh deploy@<new host> \
     'cd /srv/ranker && umask 077 && grep -v "^SESSION_SECRET=" .env > .env.new && cat >> .env.new && test "$(grep -c "^SESSION_SECRET=." .env.new)" = 1 && mv .env.new .env' \
     && echo OK
   ```

3. **Server:** enter the other secrets in `.env` again. They are not in the backup: `LLM_PROVIDER`, `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `OPENROUTER_AGENT_MODEL`, `LLM_MONTHLY_BUDGET_USD`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `ADMIN_TOKEN`, `SENTRY_DSN` and `SENTRY_ENVIRONMENT`. `.env.example` explains each one and lists the optional settings, so add any that you had changed. Keep the new `POSTGRES_PASSWORD`.
4. **Server:** `docker compose -f compose.prod.yaml up -d --wait db`.
5. Restore the dump with steps 2 and 3 of [Restore on the same host](#restore-on-the-same-host). The new database is already empty. Then **server:** run `ANALYZE` as in step 4 there.
6. Point `topfit.duckdns.org` at the new address on duckdns.org. Do this before starting the site, because Caddy needs it to get a certificate.
7. **Server:** `IMAGE_TAG=<the tag production ran> ./deploy.sh`. The images are public.
8. **Your computer:** `make smoke PUBLIC_HOSTNAME=topfit.duckdns.org`, then open the site in a browser that used it before and check that your saved jobs are there.
9. Update the GitHub Actions secrets `DEPLOY_HOST` and `DEPLOY_KNOWN_HOSTS` (`ssh-keyscan -t ed25519 <new host>`), or the next push deploys to the old server.
10. Set up backups again from step 5 of [First setup](#first-setup), with a new token. Delete the old token, then the old VM and its disk.

### Compromised server

**The token on the server can delete backups.** GitHub has no permission that allows uploading but not deleting. So, in this order:

1. **Delete the token on GitHub first** (Settings, Developer settings, Fine-grained tokens). Backups that still exist are safe from then on.
2. Download the newest complete backup from **before** the break-in, and do not trust any later one: it may be forged, and a real restore runs as a database superuser. On its release page, check that the files were uploaded that same night.
3. Move to a new host as above. Create a new `SESSION_SECRET` instead of restoring it (`openssl rand -hex 32`), because the old one is known. All guests then lose access to their data, so say that on the site.
4. Replace every other secret in `.env`, the deploy key and the DuckDNS token.
5. Delete the old VM.

The backups themselves stay unreadable to the attacker, because the private key was never on the server. The database on the server was readable.

The copy that the owner keeps after a drill (until the backup is 31 days old) is the only one that the token cannot reach.

## Shutting the service down for good

The newest backup is kept only until the service is restored or shut down. At shutdown, delete all user data:

1. **Server:** remove the cron entry with `crontab -e`, then `docker compose -f compose.prod.yaml down -v`.
2. Delete every `backup-*` release, or simply the whole private repository. That also stops the daily alert.
3. Delete the owner's downloaded copies.
4. Delete the VM **and its disk**, plus any disk snapshot.
5. Delete the GitHub token and, last, the age key.

## Service problems

Run these on the **server**. `psql` means `docker compose -f compose.prod.yaml exec -T db psql -U ranker -d ranker -c "<query>"`.

### Look at the graphs first

Grafana shows speed, errors, memory, imports and AI spending: `https://<PUBLIC_HOSTNAME>/grafana/`, user `admin`. Read the password on the server:

```bash
cut -d= -f2 /srv/ranker/grafana.env
```

[The monitoring guide](operations/monitoring.md) explains each alert and how to set a new password. If the server is short of memory, stop monitoring. The site does not need it:

```bash
docker compose -f compose.prod.yaml stop prometheus grafana node-exporter
```

### A new version is broken

Every deploy ends with a line that says how to go back. On the server, in `/srv/ranker`:

```bash
SKIP_MIGRATE=1 IMAGE_TAG=<previous tag> ./deploy.sh
```

`PREVIOUS_IMAGE_TAG` in `.env` holds the tag. Without `SKIP_MIGRATE=1` the rollback stops, because the old image does not know the newer migrations. The database stays on the new schema. For the Phase 6 migrations (0015 and 0016) the tests of the previous version passed on that schema on 2026-12-24. Check this again for later migrations.

Deploy outside the import times (03:30 to 07:30 and 15:30 to 17:00 IST), so that migrations do not wait for an import. A migration that waits 10 seconds for a lock stops the deploy, and the old version keeps running. Run the deploy again.

**This also happens by itself.** If the new version does not start within 4 minutes, `deploy.sh` starts the one before it and the CI job fails with "runs again". `.env` then names the old version. It does not cover a version that starts and then misbehaves, or a failed smoke test: go back by hand as above. If neither version starts, look at `docker compose -f compose.prod.yaml logs --tail=100 api`.

### A job source is down

Its runs fail and the other sources continue. An empty or failed run never expires that source's jobs, so search keeps working with older data.

```sql
SELECT source, status, started_at, fetched, inserted, expired, failed
FROM ingest_runs WHERE started_at > now() - interval '3 days' ORDER BY started_at DESC;
```

If only one source fails, wait for the next nightly run. If it fails for days, check its credentials in `.env` and whether its API changed.

### The language model is down or the budget is spent

Search keeps working with rules and scoring only, and marks its answers `degraded`. Chat shows a message instead of an answer.

```sql
SELECT purpose, model, error, count(*) FROM llm_calls
WHERE NOT success AND created_at > now() - interval '1 day' GROUP BY 1, 2, 3 ORDER BY 4 DESC;
SELECT sum(cost_usd) FROM llm_calls WHERE created_at >= date_trunc('month', now() AT TIME ZONE 'utc') AT TIME ZONE 'utc';
```

After 5 failures in a row a model is not called for 60 seconds, so that users do not wait for each timeout. Then one call tests it. The log lines are `llm_paused` and `llm_resumed`.

Check the provider's status page, the key and its credit, and `LLM_MONTHLY_BUDGET_USD`. After a change in `.env` run `docker compose -f compose.prod.yaml up -d api worker`. `restart` does not read the file again.

### The index is too small

```sql
SELECT source, status, count(*) FROM jobs GROUP BY 1, 2 ORDER BY 1, 2;
```

Look for failed runs with the query above, then run one source by hand: `docker compose -f compose.prod.yaml exec worker python -m ranker.cli ingest <source>`.

## Drill log

| Date (UTC) | Data | Backup | Dump size | Result | Time |
|---|---|---|---|---|---|
| 2026-12-23 | **Synthetic** rehearsal: 20,050 jobs, 500 users, 40,000 searches, 607 MB database. Throwaway key, stub instead of GitHub | made in 18 s | 104 MiB | Passed, all counts exact | 40 s, 27 s of it the restore |
| 2026-12-24 | **Real production backup**, restored on the owner's computer: 7,073 jobs, 8 users, 62 searches, 199 MB database, revision 0014 | `backup-20261224T075903Z`, made in 5 s. Uploaded by hand, because the server had no token yet | 40 MiB | Passed | 263 s, 196 s of it the app start on a busy laptop |
