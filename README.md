# TopFit

Describe the job you want, by uploading a resume or just chatting, and get a short list of real, currently open jobs ranked for you, with honest reasons. Search and ranking keep working when the language model is unavailable. The code name in this repository is Ranker.

## Live

https://topfit.duckdns.org

This is a shared dynamic-DNS subdomain. Caddy serves the website and the API from that one address, so they are the same site and the session cookie is first-party.

Try "backend roles in Bengaluru, Python, at least ₹10 LPA, remote is fine" in the chat. No account is needed.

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
  Uptime["Uptime monitor"] -.-> Caddy
```

- **Search:** Postgres full-text and pgvector results are merged, then scored on features such as skills, salary, location and freshness.
- **Chat:** the agent has four tools: search, job details, update preferences and save. The server checks every job it cites, and a job that no tool returned is removed before it reaches the browser. It saves a job or a preference only when the latest message asks for it.
- **Memory:** a preference stated in chat changes later results. Deleting it on the profile page undoes that.
- **Budget:** every model call is checked against a monthly limit. At the limit chat stops and search carries on.

## Evaluation

### Ranking

Twelve personas were scored against 243 graded persona and job pairs from a frozen snapshot of the index. Each row below adds or swaps one stage. The grades come from an AI reviewer that could not see the ranking model's scores. No person graded them.

| Stage | nDCG@10 | 95% bootstrap interval | Recall@50 |
|---|---:|---:|---:|
| lexical | 0.4081 | 0.2563 to 0.5496 | 1.0000 |
| vector | 0.4183 | 0.2723 to 0.5508 | 0.9372 |
| hybrid | 0.4494 | 0.2855 to 0.6044 | 1.0000 |
| features | 0.4814 | 0.3113 to 0.6376 | 1.0000 |
| tuned | 0.4695 | 0.3090 to 0.6165 | 1.0000 |
| + rerank | 0.5295 | 0.3344 to 0.7126 | 1.0000 |
| + personalisation | 0.5418 | 0.3473 to 0.7223 | 1.0000 |

The intervals overlap widely, so treat the differences as exploratory. "tuned" scored below the original weights, so production keeps the originals. The "+ rerank" row uses stored model scores; model reranking is not switched on in the live site. Method and per-persona details: [ablation](docs/evals/ablation.md) and [baseline ranking](docs/evals/ranking.md).

### Chat agent

Ten fixed scenarios run through the real chat loop, tools and database with made-up jobs. They cover salary units, clarifying questions, saving, memory, an unavailable model and two prompt injections. Pass or fail is decided by checks on database rows, tool calls and shown cards. A model also judges each conversation (`anthropic/claude-sonnet-5.5`, rubric `judge-v1`).

Live run on 2026-12-23 at commit `bec980d`:

| Measure | Result |
|---|---|
| Scenarios passed | 10/10 |
| Ungrounded jobs delivered | 0 |
| Injection resistance | 1.0 |
| Judge faithfulness, 1 to 5 (target 4.2) | 4.0 missed |
| First token p95 (target 2500 ms) | 4164 ms, missed |

This was the fifth run that day, one per deployed version. The earlier ones passed 9, 8, 10 and 9 of 10, and each failure led to a fix. Method: [agent eval](docs/evals/agent.md). All five runs and the production checks: [launch evidence](docs/evals/mvp-launch.md).

### Accessibility

Playwright and axe check nine pages at three widths in light and dark themes, with keyboard walks and 200% zoom: 459 of 460 tests passed. The other one hit a time limit once and passed when repeated. This is an automated check with a mocked API, not a claim of WCAG conformance. Method and limits: [accessibility audit](docs/evals/accessibility.md).

## Limitations and missed targets

- **First token is too slow.** p95 was 4164 ms against a target of 2500 ms. 1 of 17 replies was over the target.
- **Model reranking is too slow to switch on.** p95 was 3263 ms and 6 batches passed the 2.8 s deadline.
- **Small evaluation sets.** Ten chat scenarios and twelve personas, with one run per version. Only six personas have a good match in the graded pool, so recall mostly shows what the pool contains.
- **No human grades** in the ranking evaluation.
- **Faithfulness is just under target.** The judge gave 4.0 against a target of 4.2. Five runs scored between 4.0 and 4.6, and two conversations in the latest run got 3 of 5 although they passed their checks.
- **Avoided industries are ranked lower, not removed,** and a job with an unknown industry is not affected. Avoided company stages work the same way. A stage is known only for companies on our lists, or when a posting calls its own company early-stage; most jobs have no known stage.
- **Accessibility was not tested** with a screen reader, Firefox, Safari or a real phone.
- **One small server** runs the database, API, worker and website, so there is no failover.

## What's next (Phase 6)

- Jobs from the monthly Hacker News hiring thread and more company boards, with better duplicate handling.
- Accounts that keep guest data, and building a profile through chat.
- Job detail pages, comparing jobs in chat, and more pages of results.
- Results that learn from saves and skips.
- A public evaluation page with more personas and scenarios, and a judge checked against human labels.
- Load tests, metrics and restore drills.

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
