# Search benchmarks

1. [Load test](#load-test-ops-09): six runs at 20 requests a second, on a laptop or a separate VM.
   This is the current procedure. Results: [docs/evals/load-test.md](../docs/evals/load-test.md).
2. [Spikes S1 and S3](#spikes-s1-and-s3-november-2026): the older comparison of exact and HNSW
   search on the production VM.

## Load test (OPS-09)

`bench/local.sh` starts its own Postgres and one API container and fills them with **synthetic
jobs only**. Never copy production data to the test machine. Nothing here needs a real key, and no
LLM is called.

**The rate limiter is off only in this bench container**, which listens on 127.0.0.1 and serves
synthetic searches. The production limits do not change, and no production file has the switch.

| Scenario | What runs for 5 minutes at 20 requests a second |
|---|---|
| A | Guest search, nothing else |
| B | The same, while `churn.py` writes to `jobs` like an ingest run for the first 2 minutes |
| C | Search with a profile session, which uses personal ranking and the feedback vector |

Sizes: `3k` (3,000 active jobs, about the size of production) and `46k` (46,000).

### Safety

| Rule | How it is enforced |
|---|---|
| Only a local address is loaded | `search.js` refuses every address except `http://127.0.0.1` and `http://localhost` |
| No real database is written | `churn.py` and `seed_profile.py` refuse a database whose name does not end in `_bench`, and any host except `127.0.0.1`, `localhost` and `db`, before they connect |
| A failing server is not loaded further | k6 stops when over 20% of requests fail after 30 seconds |
| A busy machine gives no result | `run` stops when other work uses over a tenth of the CPUs, and marks a run invalid when that happened during it |
| No run is hidden | Each run gets its own number. Nothing is overwritten |

### On a laptop

Needs Docker, 8 or more CPUs, 4 GB of free RAM and 6 GB of free disk. Close other heavy programs
and stop tests and builds.

```bash
export BENCH_IMAGE=ranker-api:bench
out=bench/results                       # any new folder
bench/local.sh image HEAD "$BENCH_IMAGE"
bench/local.sh up
bench/local.sh load                     # 5 to 10 minutes
for size in 3k 46k; do
  for scenario in A C B; do             # B last: it leaves dead rows behind
    bench/local.sh run $scenario $size $out || break 2
  done
done
bench/local.sh down                     # removes the containers, the data and the cookie
docker image rm "$BENCH_IMAGE"
```

One run takes about 7 minutes. It restarts the API, sends 1 request a second for a minute, then
measures. A missed threshold is a result (`exit code 99`) and does not stop the loop. **Do not
repeat a run because of its numbers.** Repeat one only when its `.env.txt` says `INVALID RUN`, and
keep both.

### On a separate VM of the production size

This is the run that decides OPS-09. Use a new VM: Standard_B2ls_v2, Ubuntu 24.04, 30 GB disk, same
region as production, with only SSH open. **Do not use the production VM**: this stack needs about
2.5 GB of RAM next to the live one, and the VM has 4 GB in total.

1. **Your computer:** build the image and copy it and the bench folder. No registry login is needed.

   ```bash
   bench/local.sh image <deployed SHA> ranker-api:bench
   docker save ranker-api:bench | gzip | ssh USER@BENCH_HOST 'gunzip | docker load'
   ssh USER@BENCH_HOST mkdir -p ranker
   scp -r bench USER@BENCH_HOST:ranker/
   ```

2. **VM:** install Docker if needed, then load the data.

   ```bash
   curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker "$USER"   # log in again
   cd ranker && free -m && df -h /
   bench/local.sh up && bench/local.sh load
   ```

3. **Your computer:** write down the CPU credits before the first run and after every run.

   ```bash
   az monitor metrics list --resource <bench VM id> --metric "CPU Credits Remaining" \
     --interval PT1M --aggregation Average --offset 15m -o table
   ```

   At 0 credits Azure limits the VM to its base speed. If that happens during a run, say so next to
   the result. Loading the data also uses credits. Wait until they have recovered.

4. **VM:** the six runs, in this order. Stop to read the credits after each one.

   ```bash
   for size in 3k 46k; do for scenario in A C B; do
     bench/local.sh run $scenario $size results || break 2
     read -r -p "Write down the CPU credits, then press Enter "
   done; done
   ```

   k6 shares the 2 CPUs with the API here, so the result is a little pessimistic. Its share is in
   each `.env.txt`.

5. **Your computer:** `scp -r USER@BENCH_HOST:ranker/results .`, add the numbers to
   `docs/evals/load-test.md`, then delete the VM **with its disk, address and network card**. The
   simplest way is to create it in its own resource group:

   ```bash
   az group delete --name <bench resource group>
   az group exists --name <bench resource group>     # false
   ```

### What a run writes

| File | Content |
|---|---|
| `A-3k-1.env.txt` | Commit, number of jobs, load before and after, CPU and memory of each container, other work, index rebuild times |
| `A-3k-1.txt`, `.json`, `.exit` | k6 output, its summary, its exit code (99 = threshold missed) |
| `A-3k-1.warmup.json` | The minute at 1 request a second |
| `B-3k-1.churn.json` | What was written, and when |

`VECTOR_MODE`, `SET_ASIDE_BELOW` and `SET_ASIDE_UNIVERSE` override single ranking values for
`api`, `run` and the older comparisons. Leave them unset for the load test: the image's own
`ranking.yaml` is what production uses. `bench/local.sh s1 OUT` still measures the SQL alone.

## Spikes S1 and S3 (November 2026)

Measures retrieval at about 50k rows on the production VM (Azure Standard_B2ls_v2: 2 vCPU,
4 GB, burstable) and feeds ADR 0004.

- **S1** clones the real jobs x25 into a separate database `ranker_bench` and compares exact vs
  HNSW vector search with 0, 1 and 3 filters (`EXPLAIN (ANALYZE, BUFFERS)`).
- **S3** runs k6 at 20 rps for 5 minutes against one uvicorn worker on `ranker_bench`.

## Safety model

| Rule | How it is enforced |
|---|---|
| Never touch the live `jobs` table | Everything runs in the database `ranker_bench` on the same Postgres server. `bench_clone` and `bench_explain` refuse any database whose name does not end in `_bench`. |
| Source is read-only | `bench_clone` opens the production database in a `READ ONLY` transaction. `bench_explain` runs every transaction `READ ONLY`. |
| Live traffic never reaches the bench api | Separate compose project `ranker-bench`; the service is named `bench-api` (not `api`) so Caddy's `api:8000` cannot resolve to it; published on `127.0.0.1:8100` only. |
| No secrets leak into the bench container | No `env_file`. It gets only the DB credentials and session secret via interpolation, an empty Anthropic/OpenRouter key and `LLM_PROVIDER=fake`. |
| Clean teardown | `down` the project, `bench_clone --drop` the database, delete `bench/config`. Nothing else is created. |
| No host installs | Python tools run in the api image already on the box; k6 runs from the pinned `grafana/k6` image. |

Run off-peak. The clone and the HNSW build compete with the live database for 2 vCPU, and the
5-minute k6 run drains burst credits (RESEARCH Pitfall 5). Prerequisites: at least 3 GB free
disk (`df -h /var/lib/docker`), at least 1.5 GB free RAM (`free -m`), and the live stack up
(`docker compose -f compose.prod.yaml ps`).

Cloning detail: every real active canonical job is copied `--factor` times with a new
`source_job_id` (`<id>~b<k>`), the real description text, and its embedding plus isotropic
Gaussian noise of L2 norm `--jitter` (0.02 keeps cosine near 0.9998; try 0.3 for about 0.96),
re-normalised. The HNSW index is dropped before the load and rebuilt after it (much faster than
incremental inserts), then `ANALYZE` runs.

## Commands for the VM, in order

All commands run as the deploy user. Replace `HOST`.

### 0. Copy the bench directory (from your workstation)

```bash
scp -r bench deploy@HOST:/srv/ranker/
```

### 1. Record the starting CPU credit balance

Azure portal, VM, Metrics, "CPU Credits Remaining" (aggregation Avg, 1 minute). CLI equivalent:

```bash
az monitor metrics list --resource <vm-resource-id> --metric "CPU Credits Remaining" \
  --interval PT1M --aggregation Average --offset 15m -o table
```

Write the number down (credits before). Also run `free -m` and `df -h /var/lib/docker`.

### 2. S1: clone real jobs x25 into `ranker_bench`

```bash
cd /srv/ranker
docker compose -f compose.prod.yaml run --rm --no-deps -T api sh -c \
  'python -m ranker.spike.bench_clone --target-db ranker_bench --factor 25 --jitter 0.02 --seed 7' \
  | tail -n1
```

The last line is a JSON summary (rows, db_size, load_seconds). `rows` should be about 25 times the
active canonical job count (about 46k for 1,838 jobs). Add `--reset` to reload an existing bench
database. The source database is the container's `DATABASE_URL` (production), read-only.

### 3. S1: exact vs HNSW EXPLAIN matrix

```bash
cd /srv/ranker
docker compose -f compose.prod.yaml run --rm --no-deps -T api sh -c \
  'python -m ranker.spike.bench_explain --dsn "${DATABASE_URL%/*}/ranker_bench" --runs 30' \
  > /tmp/bench_explain.json
cat /tmp/bench_explain.json
```

Modes: `exact`, `hnsw` (ef_search 200, iterative relaxed_order, planner's choice) and
`hnsw+index` (same, with `enable_seqscan` off so the index is used). Filter sets: `none` (only the
default India geo clause), `city` (Bengaluru + remote ok), `city+salary+seniority`. For each, the
JSON has `lex`, `vec`, `hybrid` and `set_aside` legs (p50/p95/max ms, rows returned, top plan node,
scan nodes, buffers) and `full` (hybrid plus set-aside, as the API runs it). Paste the whole file
into the plan summary. Pass `--queries-file` to use a different query list (default: 5 built-in
queries cycled).

### 4. S3: prepare the bench api

```bash
cd /srv/ranker
# Ranking config copy, so vector_mode can change without touching production.
IMG=$(docker compose -f compose.prod.yaml config --images | grep ranker-api | head -n1)
mkdir -p bench/config
cid=$(docker create "$IMG")
docker cp "$cid:/app/config/." bench/config/
docker rm "$cid"
chmod -R a+rX bench/config
grep vector_mode bench/config/ranking.yaml        # exact (current default)

cd bench
docker compose -p ranker-bench --env-file ../.env -f compose.bench.yaml up -d --wait
curl -fsS "http://127.0.0.1:8100/api/jobs/search?q=backend%20python%20bengaluru" | head -c 300; echo
```

If `up` fails with a network error, run `docker network ls` and retry with
`PROD_NETWORK=<name of the live stack default network>` prefixed to the command.

### 5. S3: k6, 20 rps for 5 minutes, 1 worker

```bash
cd /srv/ranker
K6=grafana/k6:1.4.2@sha256:3656673de3f30424e8ebcfa46acd9558d83b6a43612d0f668ffeac953950c6c7
docker run --rm --network host -v "$PWD/bench:/bench:ro" \
  -e BASE_URL=http://127.0.0.1:8100 -e CACHE=cold \
  "$K6" run /bench/search.js | tee /tmp/k6_exact_cold.txt
```

Thresholds are in the script (`p(95)<300`, `http_req_failed rate<0.01`); k6 exits non-zero if
one fails. `CACHE=cold` (default) appends a random word to every query so the query-embedding
cache never hits (worst case, each request runs fastembed). Optionally repeat with `-e CACHE=warm`
for the repeat-query case. Record p50/p95/p99, failures, `search_degraded_responses` and
`search_empty_results`. During the run, in another shell:

```bash
docker stats --no-stream
```

### 6. Record the ending CPU credit balance

Same metric as step 1, immediately after the run (credits after). If the balance reached 0 the
VM throttled to its 30% baseline; say so, and report the sustainable rate at base CPU honestly.

### 7. Optional: repeat S3 with HNSW

Only if step 3 says HNSW wins somewhere. Wait for credits to recover first.

```bash
cd /srv/ranker/bench
sed -i 's/^\(  vector_mode:\) *[a-z]*/\1 hnsw/' config/ranking.yaml
grep vector_mode config/ranking.yaml
docker compose -p ranker-bench --env-file ../.env -f compose.bench.yaml up -d --force-recreate --wait
# then repeat step 5 with the output file named k6_hnsw_cold.txt
```

### 8. Teardown (always)

```bash
cd /srv/ranker/bench
docker compose -p ranker-bench -f compose.bench.yaml down
cd /srv/ranker
docker compose -f compose.prod.yaml run --rm --no-deps -T api sh -c \
  'python -m ranker.spike.bench_clone --target-db ranker_bench --drop'
rm -rf bench/config
docker compose -f compose.prod.yaml ps          # live stack still healthy
curl -fsS https://<domain>/api/readyz
```

`--drop` runs `DROP DATABASE ranker_bench WITH (FORCE)` and prints `{"dropped": true, ...}`. The
production `ranker` database is not touched by any step.

## Local check (no VM)

```bash
cd backend
uv run pytest tests/test_bench_clone.py -s     # clones a seeded database, runs the matrix, drops it
```
