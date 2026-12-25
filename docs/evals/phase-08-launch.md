# Phase 8 launch: live evidence

**Status:** live since 2026-12-25 with the owner's approval, commit `0b2705b` ([CI run](https://github.com/6sLOGAN78/TopFit/actions/runs/51737106602)). The link has not been shared yet, so the two-week count has not started.

This deploy changed: database migration 0018 (a role for each user), three new services (Prometheus, Grafana, node-exporter), one line in the server's crontab, and a new file `grafana.env` with a random password. To go back, run on the server, in `/srv/ranker`: `SKIP_MIGRATE=1 IMAGE_TAG=sha-f200a3a ./deploy.sh`.

## Live checks (2026-12-25)

| Check | UTC time | Result |
|---|---|---|
| All CI jobs, images and deploy | 06:08 to 06:23 | Pass |
| Live image tag, migration, services | 06:23 | `sha-0b2705b`, 0018, all eight services running |
| Smoke test, first run | 06:23 | Pass, with a warning: Grafana answered 502. Its first start took about a minute because it was building its database |
| Smoke test, second run | 06:24 | 10 of 10, including: Grafana needs a login and refuses the default password, `/metrics` is not public |
| Prometheus targets | 06:23 | `api`, `worker` and `node` are up, no alert is firing |
| Dashboards | 06:24 and 06:32 | Every panel's query was run on the server. All had data except the four on AI calls, cost, tokens and answer time, because there had been no AI call since the deploy. The calls, cost and answer time appeared after the first chats. Nobody has looked at the dashboards signed in yet |
| `/evals` | 06:26 | Shows the published results, no browser errors |
| `/admin` as a guest | 06:24 | "Page not found", and `/api/admin/stats` answers 404 |
| Admin numbers | 06:27 | Read on the server with the code behind the page: AI cost per day and zero real users. The page itself has not been opened by the owner yet |
| Roles | 06:24 | One account is `admin`. Seven guests made by our own tests are `tester` |
| Search, resume, feed, save, skip, chat, comparison, memory, deleting a guest | 06:31 | Pass, done by the demo recording with a made-up resume |

## New design (2026-12-25)

Commit `529e9f7`, approved by the owner from screenshots ([CI run](https://github.com/6sLOGAN78/TopFit/actions/runs/51780531135)). It changed the website and the wording of the match reasons, with no database change.

| Check | Result |
|---|---|
| All CI jobs, images and deploy | Pass |
| Smoke test | 10 of 10 |
| Live home page and search at desktop and phone size | Pass, no browser errors. Not tried on a real phone |
| Test data | At least three guests from these checks were not deleted. They have no personal data |

A 25-second video of the new design is [published](https://github.com/6sLOGAN78/TopFit/releases/download/video-2026-12-25/topfit-video.mp4).

## Demo video

Approved by the owner and [published](https://github.com/6sLOGAN78/TopFit/releases/download/demo-2026-12-25/topfit-demo.mp4) on 2026-12-25 (LNCH-03).

## Memory

The server has 3905 MB. Under 300 MB available would mean switching monitoring off.

| When | UTC time | Available | Prometheus + Grafana + node-exporter |
|---|---|---|---|
| During the morning import, before this deploy | 2026-12-24 23:18 | 984 MB | not installed |
| Right after the deploy | 06:23 | 2440 MB | 98 MB |
| After the first demo | 06:27 | 2316 MB | 145 MB |
| Lowest point in the first minutes | until 06:32 | 2236 MB | |
| Lowest point during the afternoon import, with monitoring | 09:43 to 11:43 | 1022 MB | running |

The rows after the deploy look good partly because the worker had just restarted (91 MB, against 1.2 to 1.4 GB after imports).

## AI money

| | USD |
|---|---|
| Spent in December, as the limit counts it (06:32) | 1.72 of 2.00 |
| Credit left at the provider | 0.46 |
| Three demo recordings | about 0.09 |
| Nightly job tagging, typical day | 0.02 to 0.06 |

At this rate chat may pause before the end of December, and the credit lasts roughly one to two weeks. Search, the feed without AI, and saved jobs keep working.

## Open

- The owner's ratings of 26 conversations (EVAL-07). Until then `/evals` says that the AI judge has not been checked against a person.
- Sharing the link, then 20 real users and 100 actions within 14 days (LNCH-02).
- Seen in the recording: chat once wrote internal job numbers ("The first two jobs I mentioned were 1231 and 23128"). The jobs were right.
