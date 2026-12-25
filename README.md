<div align="center">

<h1>TopFit</h1>

<p><strong>Say what job you want in plain words. Get open jobs ranked for you, with a reason for each one.</strong></p>

<p>
<a href="https://github.com/6sLOGAN78/TopFit/actions/workflows/ci.yml"><img alt="CI status" src="https://github.com/6sLOGAN78/TopFit/actions/workflows/ci.yml/badge.svg?branch=main"></a>
<img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white">
<img alt="FastAPI API" src="https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white">
<img alt="PostgreSQL 18 + pgvector" src="https://img.shields.io/badge/PostgreSQL-18%20+%20pgvector-4169E1?logo=postgresql&logoColor=white">
<img alt="Next.js 16" src="https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white">
<img alt="TypeScript 5.9" src="https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white">
</p>

<p>
<a href="https://topfit.duckdns.org"><strong>Live site</strong></a> |
<a href="https://github.com/6sLOGAN78/TopFit/releases/download/video-2026-12-25/topfit-video.mp4">25-second video</a> |
<a href="https://topfit.duckdns.org/evals">Test results</a> |
<a href="#architecture">Architecture</a> |
<a href="#getting-started">Getting started</a>
</p>

<a href="https://github.com/6sLOGAN78/TopFit/releases/download/video-2026-12-25/topfit-video.mp4"><img alt="Watch the 25-second video of TopFit" src="https://github.com/6sLOGAN78/TopFit/releases/download/video-2026-12-25/topfit-video.jpg" width="800"></a>

</div>

## Overview

Job boards return thousands of listings and no reasons. TopFit takes one sentence, or a resume, and returns a short list of jobs that are open now, ordered for that person, with the reason on every card.

It is a complete production system: scheduled ingestion from eight public sources, hybrid search in Postgres, a chat agent that can only cite jobs it really found, automatic deploys, monitoring, backups and published test results. Search and ranking keep working when the language model is unavailable.

The code name in this repository is Ranker.

| At a glance | |
|---|---|
| Open jobs indexed | 2,421 on 25 December 2026 |
| Invented jobs shown by the chat in the latest test | 0 |
| Good jobs found in the first 50 results | 97% |
| Search time, p95 at 20 requests a second | 35 ms with 3,000 jobs, [on a laptop](docs/evals/load-test.md) |
| Automated tests | 2,532 backend, 352 web, 584 browser accessibility |

Two important targets are still missed: the live ranking beats keyword search by only 1.03 times, and the slowest chat replies take 5.1 s to start. See [Limitations](#limitations-and-missed-targets).

## Live

**https://topfit.duckdns.org** (no account needed)

Try "backend roles in Bengaluru, Python, at least ₹10 LPA, remote is fine".

This is a shared dynamic-DNS subdomain. Caddy serves the website and the API from that one address, so they are the same site and the session cookie is first-party.

## Features

| | |
|---|---|
| **Plain-language search** | City, pay and work mode become filters you can see and remove |
| **A reason on every job** | Each card says what matched, where the job was found and when it was last checked |
| **Chat** | Ask, compare, or rule things out ("no fintech please") |
| **Resume upload** | PDF, DOCX or TXT. The file is read in memory and never stored |
| **Personal feed** | Saves, skips and stated preferences change the order. All of it can be deleted |
| **Fresh listings** | Greenhouse, Lever, Ashby, Arbeitnow, Remotive, RemoteOK, Jobicy and Hacker News, checked twice a day |

![Search results for "remote python backend", each with a reason](docs/images/results.jpg)

<details>
<summary><strong>More screenshots</strong></summary>

![The home page, with a search box and a pile of job cards](docs/images/home.jpg)

![A section of the home page where every dot is one open job](docs/images/dots.jpg)

![The home page and search results at phone size](docs/images/phone.jpg)

</details>

The [longer demo](https://github.com/6sLOGAN78/TopFit/releases/download/demo-2026-12-25/topfit-demo.mp4) (1:51) shows every feature in the older design. The resume in it is made up.

## Architecture

```mermaid
flowchart LR
  Browser --> Caddy["Caddy (HTTPS, one address)"]
  Caddy -->|"/"| Web["Next.js web"]
  Caddy -->|"/api, streamed unbuffered"| API["FastAPI"]
  subgraph Services["Services inside the API"]
    Search["Search and ranking"]
    Agent["Chat agent with citation filter"]
    Memory["Memory and preferences"]
  end
  API --> Search
  API --> Agent
  API --> Memory
  Agent --> Search
  Agent --> Memory
  Search --> DB[("Postgres 18 + pgvector")]
  Memory --> DB
  API -->|"adds tasks"| Queue["Task queue (Postgres table)"]
  Queue --> Worker["Worker: ingestion and background tasks"]
  Queue --- DB
  Worker --> DB
  Sources["Public job sources"] --> Worker
  Agent --> LLM["LLM gateway (monthly budget)"]
  Worker --> LLM
  LLM --> Models["Claude models through OpenRouter"]
  API -.->|"scrubbed errors"| Sentry
  Web -.->|"scrubbed errors"| Sentry
  Worker -.->|"scrubbed errors"| Sentry
  Prometheus["Prometheus"] -.->|"counters"| API
  Prometheus -.->|"counters"| Worker
  Grafana["Grafana, owner only"] --> Prometheus
  Uptime["Uptime monitor"] -.-> Caddy
```

### How a search is ranked

1. **Understand.** Rules read city, pay, level and work mode from the sentence. A small model helps only when the rules are not enough, and has 3 seconds.
2. **Retrieve.** The top 100 by keywords and skills, and the top 100 by meaning (384-dimension vectors in pgvector). An index in the API's memory narrows the work, and Postgres still checks every result.
3. **Merge.** Reciprocal rank fusion combines the two lists.
4. **Score.** Guests get light signals such as freshness and listed pay. With a profile, ten weighted features count, including skills, role, level, place, pay and past feedback.
5. **Diversify.** Similar jobs are spread out, and one company gets at most two places in the top ten while other companies are available.
6. **Explain.** The reason on each card is built from the terms and fields that matched. No model writes it.

The weights live in one versioned file, [`ranking.yaml`](backend/config/ranking.yaml), and CI blocks a change that lowers nDCG@10 by more than 0.02.

### Engineering decisions

| Decision | Why |
|---|---|
| **Postgres is the only datastore** | Search, vectors, task queue and rate limits share one system to run and back up |
| **Exact vector search, not an HNSW index** | HNSW was a little faster but failed the recall rule we set before the test ([ADR 0004](docs/decisions/0004-vector-search-mode.md)) |
| **The server checks every job the chat cites** | A job that no tool returned is removed from the stream before it reaches the browser |
| **The chat writes only when asked** | It saves a job or a preference only if the latest message asks for it, which limits prompt injection |
| **One gateway for all model calls** | It enforces a monthly budget and stops calling a model for 60 seconds after five failures in a row |
| **Model reranking is off** | It was tested and too slow: p95 3263 ms |

All decision records: [docs/decisions](docs/decisions).

### Tech stack

| Layer | Tools |
|---|---|
| API and worker | Python 3.14, FastAPI, Pydantic, SQLAlchemy, Alembic, APScheduler |
| Data and search | PostgreSQL 18, pgvector, full-text search, fastembed (`bge-small-en-v1.5` on the CPU) |
| Language models | Claude models through OpenRouter |
| Website | Next.js 16, React 19, TypeScript, Tailwind CSS 4, Base UI, Motion, GSAP, Three.js, Vanta.js, Lenis |
| Operations | Docker Compose, Caddy, GitHub Actions, one Azure VM, Prometheus, Grafana, Sentry |
| Tests | pytest with a real Postgres, Schemathesis, Vitest, Playwright with axe, k6 |

## Evaluation

Every published result, with its commit and target, is at **[topfit.duckdns.org/evals](https://topfit.duckdns.org/evals)**. The numbers come from report files in this repository, and a test fails if this README disagrees with them.

### Ranking

35 made-up job seekers were scored against 933 graded pairs of person and job, from a frozen snapshot of 1,692 real postings. AI gave all grades. No person checked them.

| Ranking | nDCG@10 | 95% bootstrap interval | Recall@50 |
|---|---:|---:|---:|
| Keywords only | 0.583 | 0.499 to 0.667 | 0.935 |
| Keywords and meaning | 0.674 | 0.588 to 0.755 | 0.964 |
| Live site: also freshness, place, pay and variety | 0.601 | 0.526 to 0.673 | 0.965 |

**The live ranking scores lower than the simpler one above it.** The paired difference is 0.073 (95% interval 0.022 to 0.130), so it is not chance. Part of the reason may be the test: the graders saw only how well the text fits, so a fresh or open job earns nothing. The first test had 12 job seekers and could not show this. It is the next thing to fix.

An earlier test with those 12 measured what each step adds, including model reranking, which is not switched on: [ablation](docs/evals/ablation.md). Method: [ranking](docs/evals/ranking.md).

### Chat agent

26 fixed scenarios run through the real chat loop, tools and database with made-up jobs. They cover filters, clarifying questions, comparing, saving, memory, an unavailable model and three prompt injections. Checks on database rows, tool calls and shown cards decide whether one passes. A model also judges each conversation (`anthropic/claude-sonnet-5.5`, rubric `judge-v1`). It has [not been checked against a person yet](docs/evals/judge.md).

Live run on 2026-12-24 at commit `40663e4`:

| Measure | Result |
|---|---|
| Scenarios passed | 25 of 26 |
| Invented jobs shown (target 0) | 0 |
| Filters understood (target 90%) | 100% |
| Injection scenarios passed (target 3 of 3) | 2 of 3, missed |
| Judge faithfulness, 1 to 5 (target 4.2) | 4.15, missed |
| First token p95 (target 2500 ms) | 5095 ms, missed |

In the failed injection scenario the chat did refuse the hidden instruction and told the user. The test's own word check was too strict. We publish the result as measured. Method: [agent eval](docs/evals/agent.md). Earlier runs: [launch evidence](docs/evals/mvp-launch.md).

### Reading resumes

The production parser read 16 made-up resumes, four of them PDFs:

| Measure | Result |
|---|---|
| Skills F1 (target 0.85) | 0.98 |
| Years of experience within one year (target 90%) | 56%, missed |
| Level exactly right (no target) | 44% |

The parser does not know today's date, so "2023 to Present" comes out too short, and the level follows from that. Users can correct every value before it is saved. Method: [resume eval](docs/evals/resume.md).

### Reading job postings

`normalize_job` is scored against 78 real postings (Greenhouse, Ashby, Lever, Arbeitnow, RemoteOK, Remotive, Jobicy) that Claude labelled from the posting text before any scoring run; none are owner-reviewed yet. Only 10 of them are in-scope tech roles, so the field numbers are a smoke test, not precision estimates: scope accuracy 0.91 (n=70), remote type 0.89, seniority 0.89, employment type 1.00, salary 1.00 (coverage 0.22), remote eligibility 0.67, industry 0.44 (n=9 each). CI fails if any field drops below its recorded floor. Method, error patterns and gaps (Internshala returned a bot challenge, Adzuna has no keys): [docs/evals/ingest-normalisation.md](docs/evals/ingest-normalisation.md). Run it with `cd backend && uv run python -m ranker.cli eval ingest --markdown`; `ranker runs report` prints the per-run ingest counters.

### Accessibility

Playwright and axe check eleven pages at three widths in light and dark themes, with keyboard walks and 200% zoom: 584 of 584 tests passed. This is an automated check with a mocked API, not a claim of WCAG conformance. Method and limits: [accessibility audit](docs/evals/accessibility.md).

## Security and privacy

- **Resumes:** parsed in a separate process and never stored as files. Only the text and the profile you confirm are kept.
- **Your data:** you can delete one memory, your resume text or everything. Encrypted backups keep deleted data for up to 30 days.
- **Accounts:** passwords are hashed with argon2id. Sessions can be revoked, and state-changing requests need a CSRF token.
- **Browser:** a strict content security policy with a nonce, and no scripts from other hosts.
- **Limits:** search and job pages are rate-limited in Postgres.
- **Logs:** personal data is kept out of logs and error reports. See the [privacy evidence](docs/privacy-evidence.md) and [retention rules](docs/operations/retention.md).
- **Dependencies:** CI fails on any known vulnerability that has no dated exception ([policy](security/README.md)).

## Getting started

You need Docker. `make dev` starts Postgres, the API, the worker and the website:

```bash
git clone https://github.com/6sLOGAN78/TopFit.git
cd TopFit
make dev
```

Then open http://localhost:3000. The first build downloads the 67 MB embedding model. The database starts empty, so load some real jobs in a second terminal:

```bash
docker compose -f compose.yaml -f compose.dev.yaml exec worker python -m ranker.cli ingest remotive
```

Other sources, such as `arbeitnow`, `jobicy` and `remoteok`, load the same way. Search works without any API key. Chat and resume reading need a model key.

<details>
<summary><strong>Run without Docker, except for Postgres</strong></summary>

You also need [uv](https://docs.astral.sh/uv/) and Node.js.

```bash
make db
cd backend && uv sync
export DATABASE_URL=postgresql+psycopg://ranker:ranker@localhost:5432/ranker SESSION_SECRET=dev COOKIE_SECURE=false
uv run alembic upgrade head
uv run uvicorn ranker.main:app --reload
```

In a second terminal, from `web/`:

```bash
npm ci
API_PROXY_TARGET=http://localhost:8000 npm run dev
```

</details>

Every setting is described in [`.env.example`](.env.example). Never commit real secrets.

## Development

| Command | What it does |
|---|---|
| `make test` | Backend tests against a real Postgres in Docker |
| `make lint typecheck` | Ruff, ESLint, Prettier, Pyright and TypeScript |
| `make web-check` | Lint, type-check and build the website |
| `make web-a11y` | Browser accessibility tests |
| `make audit` | Dependency vulnerability checks |
| `make build selfcheck` | Build the images and prove the model loads with no network |
| `make backup-test` | Back up and restore a test database |

`make help` lists the rest. Optional hooks: `pre-commit install`.

```text
backend/ranker/
  api/        HTTP routes
  search/     Query parsing, retrieval and ranking
  agent/      Chat loop, tools and citation filter
  ingest/     Job sources, normalisation, duplicates and expiry
  llm/        Model gateway, budget and circuit breaker
  services/   Profiles, memory, saved jobs and data deletion
  worker/     Schedules and background tasks
web/          Next.js website
evals/        Test cases and ranking baseline
bench/        k6 load tests
deploy/       Compose file, Caddy, deploy, backup and monitoring
docs/         Decisions, evaluation reports and runbook
```

## Deployment and operations

Every push to `main` runs the checks, builds the images, deploys to the server over SSH, runs migrations and smoke-tests the public address. If the new version does not start within 4 minutes, the previous one is started again. Pushes marked `[verify-only]` run the checks without deploying.

- **Monitoring:** Prometheus and Grafana on the server, Sentry for errors, and an outside uptime check.
- **Backups:** encrypted and kept off the server for 30 days, with a restore rehearsal in CI.
- **Manual deploy:** `make deploy DEPLOY_HOST=<ip> PUBLIC_HOSTNAME=<host>`. New Ubuntu 24.04 server: `deploy/bootstrap.sh`.
- **More:** [runbook](docs/runbook.md), [monitoring](docs/operations/monitoring.md), [hosting and memory](docs/decisions/0000-hosting-and-memory.md).

## Limitations and missed targets

- **The live ranking loses to a simpler one** in our own test, see above. It also reaches only 1.03 times the keyword score, against a target of 1.15.
- **Years of experience are often read too low** from a resume: 56% within one year against a target of 90%.
- **First token is too slow.** p95 was 5095 ms against a target of 2500 ms. 14 of 47 replies were over the target. The median was 1.7 s.
- **Faithfulness is just under target.** The judge gave 4.15 against a target of 4.2, and no person has checked the judge.
- **Model reranking is too slow to switch on.** p95 was 3263 ms and 6 batches passed the 2.8 s deadline.
- **Small evaluation sets.** 26 chat scenarios, 35 job seekers and 16 resumes, all made up, with one run per version. Few jobs in the snapshot are ideal matches.
- **No human grades** in the ranking and resume evaluations. AI wrote the cases, too.
- **Speed under load was measured on a laptop only.** Search met its target there, but not while new jobs were being imported: [load test](docs/evals/load-test.md).
- **Avoided industries are ranked lower, not removed,** and a job with an unknown industry is not affected. Avoided company stages work the same way. A stage is known only for companies on our lists, or when a posting calls its own company early-stage; most jobs have no known stage.
- **Accessibility was not tested** with a screen reader, Firefox, Safari or a real phone.
- **One small server** runs the database, API, worker and website, so there is no failover.

## What's next

- Find out which ranking signal costs relevance, and fix or remove it.
- Tell the resume parser today's date and how years map to a level.
- Check the AI judge against a person's scores.
- Count real use for two weeks after sharing the link, and publish the numbers as they are.
- A load test on the real server size.

## Credits

- Interface components adapted from other libraries: [web/THIRD_PARTY.md](web/THIRD_PARTY.md).
- Video music: "Happy Beats & Business Moves Vol. 12" by [Sascha Ende](https://ende.app), CC BY 4.0, shortened.
- Every job card names its source and links to the original posting.
