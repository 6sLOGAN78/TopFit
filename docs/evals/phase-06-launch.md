# Phase 6 launch evidence

**Status:** live since 2026-12-24 with the owner's approval. **Open:** the load test on production hardware (skipped).

## Local checks (2026-12-24, load test and browser matrix at `93c4d66`; the backend was tested again after the review fixes)

| Check | Result |
|---|---|
| Backend tests, lint, types, API description | 130 of 130 files, clean |
| Web tests, lint, types, build | 317 tests, clean |
| Browser accessibility matrix | 460 of 460 |
| Dependency audit | Pass, with accepted Pillow exceptions until 2027-01-22 |
| Backup scripts and a restore rehearsal with made-up data | 71 passed |
| Migrations up, down to 0014, and up again on an empty database | Pass |
| Migrations 0015 and 0016 while another connection writes jobs | 8 of 8 passed, after a deadlock was fixed |
| Previous version `bec980d` on the new schema (rollback) | Pass, except two tests that compare the schema with a fixed list |
| Ranking gate, nDCG@10 | 0.5692 against 0.5781, drop 0.0089 of the 0.02 allowed. Pass |
| Load test on a laptop | Guest and profile search pass, search during writes misses ([details](load-test.md)) |

## Live checks

| Check | UTC time | SHA | Result | Pass or miss |
|---|---|---|---|---|
| Provider confirmed | 2026-12-24 07:05 | - | OpenRouter, small model Claude Haiku 5.5, read from the server settings | Pass |
| First backup, before the deploy | 2026-12-24 07:59 | `bec980d` | `backup-20261224T075903Z`, revision 0014, checksums match on GitHub. Made on the server with the same script, uploaded from the owner's computer. **Nightly backups are not running yet**: the server has no token | Pass |
| Nightly backups | 2026-12-24 10:57 | `4798581` | The server made and uploaded two backups itself, the second with the bare environment that cron uses (31 s). Checksum matches, the private key opens it, and the `retention` workflow passed. Cron entry added for 20:30 UTC; its first scheduled run is tonight | Pass |
| Retention workflow | 2026-12-24 08:02 | - | One manual run succeeded | Pass |
| Restore drill, with dump size | 2026-12-24 08:05 | `bec980d` | `DRILL PASSED` in 263 s, dump 40 MiB | Pass |
| Deployed SHA | 2026-12-24 08:20 | `bc099a5` | All CI jobs passed, database at 0016. Previous version `bec980d` | Pass |
| Smoke test, /about, /privacy, a job page, an impression | 2026-12-24 08:28 | `bc099a5` | All answered 200, not degraded. 5 impressions stored from one browser visit. Search took 26 to 38 ms inside the server for 6 of 7 searches, and 232 ms for the first one after the start | Pass |
| HN backfill: comments, calls, jobs, cost | 2026-12-24 08:23 | `bc099a5` | 226 comments, 226 calls, 445 roles read, 146 jobs stored, 299 outside our scope. $0.0560 for reading and $0.0089 so far for missing details, against a limit of $0.50. No failures | Pass |
| Ten random HN jobs against their comments | 2026-12-24 08:28 | `bc099a5` | Link, company and title right in 10. Work place or region right in 5, not stated in the comment or only partly right in 4, wrong in 1 (see below) | See below |
| Dedupe report | 2026-12-24 08:35 | `bc099a5` | 175 merged pairs, 5 flagged for review, 88 near misses. Sweep queued by hand after the deploy | Recorded |
| Logs report | 2026-12-24 08:35 | `bc099a5` | 70 guest rows. 1,000 searches a day for 90 days would need 512 MiB, under the 1 GiB guard | Pass |
| Load test A, 3,000 and 46,000 jobs | - | - | Skipped with the owner's approval: it needs a paid temporary VM. [Laptop results](load-test.md) | Open |
| Load test B, 3,000 and 46,000 jobs | - | - | Skipped with the owner's approval: it needs a paid temporary VM. [Laptop results](load-test.md) | Open |
| Load test C, 3,000 and 46,000 jobs | - | - | Skipped with the owner's approval: it needs a paid temporary VM. [Laptop results](load-test.md) | Open |
| Ranking gates and SPEC 10.4 deviations | 2026-12-24 | - | MMR and the feedback vector passed the gate and stay on. The owner approved the plan that keeps the deviations | Pass |

## Hacker News: what the ten jobs showed

- **Wrong:** Sphinx Defense "Corporate Security Manager" is in Colorado Springs, but we show it as remote with the region not stated. It is also not a tech job.
- **Region not in the comment, or only part of it:** Distru (Americas and Europe, stored as Europe), Serendy and AI Sound Lab (stored as Europe, the comment only says remote), Coder (United States, but the comment line does not say remote).
- **Why it matters:** an on-site job abroad is left out, but one that is wrongly read as remote gets in. Of the 146 jobs, nearly all are stored as remote.

### Fix, the same day (`4798581`)

The model had read the Sphinx Defense job correctly. Our own rules then searched the whole comment
and used "Remote" from another role. Regions had the same fault: four DuckDuckGo jobs were shown as
US only because other roles in that comment are. Now only the role itself and the first line of the
comment count, and enrichment no longer guesses a region for Hacker News jobs.

- **Live jobs:** 146 before, 133 after. The 13 hidden ones are office or hybrid jobs abroad. 16 others got a
  different region label. The stored answers were reused, so there were no new model calls.
- **New random sample of 15:** all 15 are remote in their comment. The region is right in 11. Two say
  "Americas and Europe" and are stored as Europe, one asks for 2 hours of CET overlap and is stored as
  Europe only, and one comment still has the placeholder "[eligible countries]".
- **Not fixed:** those region cases. The shared region rules do not know "Americas" and read a time zone as a place.
