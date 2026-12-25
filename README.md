# TopFit

Describe the job you want, by uploading a resume or just chatting, and get a short list of real, currently open jobs ranked for you, with honest reasons. Search and ranking keep working when the language model is unavailable. The code name in this repository is Ranker.

![The TopFit home page, with a search box and a pile of job cards](docs/images/home.jpg)

## Live

https://topfit.duckdns.org

This is a shared dynamic-DNS subdomain. Caddy serves the website and the API from that one address, so they are the same site and the session cookie is first-party.

Try "backend roles in Bengaluru, Python, at least ₹10 LPA, remote is fine" in the chat. No account is needed.

[![TopFit: find open jobs that fit you](https://github.com/6sLOGAN78/TopFit/releases/download/video-2026-12-25/topfit-video.jpg)](https://github.com/6sLOGAN78/TopFit/releases/download/video-2026-12-25/topfit-video.mp4)

**Video (25 seconds):** [topfit-video.mp4](https://github.com/6sLOGAN78/TopFit/releases/download/video-2026-12-25/topfit-video.mp4). Music: "Happy Beats & Business Moves Vol. 12" by [Sascha Ende](https://ende.app), CC BY 4.0, shortened.

**Longer demo (1:51), in the older design:** [topfit-demo.mp4](https://github.com/6sLOGAN78/TopFit/releases/download/demo-2026-12-25/topfit-demo.mp4). The resume in it is made up.

## What it does

- **Search in plain words.** City, pay and work mode turn into filters you can see and remove.
- **A reason on every job.** Each card says what matched, where the job was found and when it was last checked.
- **Chat.** Ask for jobs, compare them, or rule things out ("no fintech please").
- **Resume upload.** PDF, DOCX or TXT. The file is read in memory and never stored.
- **It learns from you.** Saves, skips and stated preferences change later results, and you can delete all of it.
- **Fresh jobs.** Eight public sources, checked twice a day: Greenhouse, Lever, Ashby, Arbeitnow, Remotive, RemoteOK, Jobicy and Hacker News.

![Search results for "remote python backend", each with a reason](docs/images/results.jpg)

![A section of the home page where every dot is one open job](docs/images/dots.jpg)

![The home page and search results at phone size](docs/images/phone.jpg)

## Built with

| Part | Tools |
|---|---|
| API and worker | Python 3.14, FastAPI, Pydantic, SQLAlchemy, Alembic, APScheduler |
| Search and data | PostgreSQL 18 with pgvector and full-text search, fastembed (`bge-small-en-v1.5`, runs on the server's CPU) |
| Language model | Claude models through OpenRouter, behind one gateway with a monthly budget |
| Website | Next.js 16, React 19, TypeScript, Tailwind CSS 4, Base UI, Motion, GSAP, Three.js, Vanta.js, Lenis |
| Running it | Docker Compose, Caddy, GitHub Actions, one Azure VM, Prometheus, Grafana, Sentry |
| Tests | pytest with a real Postgres, Vitest, Playwright with axe |

Interface components adapted from other libraries are credited in [web/THIRD_PARTY.md](web/THIRD_PARTY.md).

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

- **Search:** Postgres full-text and pgvector results are merged, then scored on features such as skills, salary, location and freshness.
- **Chat:** the agent has four tools: search, job details, update preferences and save. The server checks every job it cites, and a job that no tool returned is removed before it reaches the browser. It saves a job or a preference only when the latest message asks for it.
- **Memory:** a preference stated in chat changes later results. Deleting it on the profile page undoes that.
- **Budget:** every model call is checked against a monthly limit. At the limit chat stops and search carries on.

## Evaluation

Every published result with its commit and target: **https://topfit.duckdns.org/evals**. The numbers there come from report files in this repository.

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

### Accessibility

Playwright and axe check eleven pages at three widths in light and dark themes, with keyboard walks and 200% zoom: 584 of 584 tests passed. This is an automated check with a mocked API, not a claim of WCAG conformance. Method and limits: [accessibility audit](docs/evals/accessibility.md).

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

## Run locally

```
make dev
```

Then open http://localhost:3000. The first build downloads the ~67 MB embedding model into the image.

## Native path

```
make db
cd backend && uv sync
DATABASE_URL=postgresql+psycopg://ranker:ranker@localhost:5432/ranker SESSION_SECRET=dev COOKIE_SECURE=false uv run alembic upgrade head
DATABASE_URL=postgresql+psycopg://ranker:ranker@localhost:5432/ranker SESSION_SECRET=dev COOKIE_SECURE=false uv run uvicorn ranker.main:app --reload
# in web/
API_PROXY_TARGET=http://localhost:8000 npm run dev
```

## Checks

```
make test lint typecheck web-check selfcheck
```

`make build` must run before `make selfcheck`. Optional hooks: `pre-commit install`.

## Ingestion quality

`normalize_job` is scored against 78 real postings (Greenhouse, Ashby, Lever, Arbeitnow, RemoteOK, Remotive, Jobicy) that Claude labelled from the posting text before any scoring run; none are owner-reviewed yet. Only 10 of them are in-scope tech roles, so the field numbers are a smoke test, not precision estimates: scope accuracy 0.91 (n=70), remote type 0.89, seniority 0.89, employment type 1.00, salary 1.00 (coverage 0.22), remote eligibility 0.67, industry 0.44 (n=9 each). CI fails if any field drops below its recorded floor. Method, error patterns and gaps (Internshala returned a bot challenge, Adzuna has no keys): [docs/evals/ingest-normalisation.md](docs/evals/ingest-normalisation.md). Run it with `cd backend && uv run python -m ranker.cli eval ingest --markdown`; `ranker runs report` prints the per-run ingest counters.

## Deploy

Every push to `main` deploys automatically: CI builds and tests, pushes images to GHCR, then SSHes to the server to run migrations, start the stack and smoke-test `https://<host>/api/readyz`. Manual fallback: `make deploy DEPLOY_HOST=<ip> PUBLIC_HOSTNAME=<host>`. First-time server setup on any Ubuntu 24.04 VM: `deploy/bootstrap.sh`. Hosting choice, memory and cold-start numbers: [docs/decisions/0000-hosting-and-memory.md](docs/decisions/0000-hosting-and-memory.md).

## Environment variables

All variables are documented in `.env.example`. Never commit real secrets.
