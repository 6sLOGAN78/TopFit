#!/usr/bin/env bash
# The load test stack, on a laptop or on a separate VM. Synthetic data only. See bench/README.md.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
project=${BENCH_PROJECT:-ranker-bench-load}
export BENCH_IMAGE=${BENCH_IMAGE:-ranker-api:bench} BENCH_CONFIG=./.config-local
# Throwaway values for a database that holds only synthetic rows and is not published.
export POSTGRES_USER=bench POSTGRES_PASSWORD=bench GHCR_OWNER=unused
export SESSION_SECRET=local-only-benchmark-session-secret-00000000
export PROD_NETWORK=$project PROD_NETWORK_EXTERNAL=false
config=bench/.config-local
compose=(docker compose -p "$project" -f bench/compose.bench.yaml --profile standalone)
k6_image=grafana/k6@sha256:3656673de3f30424e8ebcfa46acd9558d83b6a43612d0f668ffeac953950c6c7
cpus=$(nproc)
# k6 gets its own CPUs when there are enough. On a 2-vCPU VM it shares them with the API.
k6_cpus=${K6_CPUS:-$([[ $cpus -ge 8 ]] && echo 4-7 || echo "0-$((cpus - 1))")}
# Work outside the bench that makes a run invalid, in busy CPUs: a tenth of the machine.
quiet=${QUIET_CPUS:-$(awk -v n="$cpus" 'BEGIN { q = n / 10; print q < 0.3 ? 0.3 : q }')}

dsn() { echo "postgresql+psycopg://bench:bench@db:5432/$1"; }
database() {
  case "$1" in
  3k) echo ranker_3k_bench ;;
  46k) echo ranker_bench ;;
  *) echo "size must be 3k or 46k" >&2; return 2 ;;
  esac
}
psql() { "${compose[@]}" exec -T db psql -qAtX -v ON_ERROR_STOP=1 -U bench "$@"; }
# Python tools run in the image under test, on the CPUs of the simulated server.
tool() {
  local name=$1; shift
  mkdir -p "$config"
  docker run --rm --name "$project-$name" --network "$project" --cpuset-cpus 0,1 --memory 1536m \
    --user "$(id -u):$(id -g)" -v "$PWD/bench:/bench:ro" -v "$PWD/$config:/config" \
    -e PYTHONPATH=/app -e DATABASE_URL="$(dsn ranker_bench)" -e SESSION_SECRET \
    -e LLM_PROVIDER=fake -e LOG_LEVEL=WARNING \
    -e PGOPTIONS='-c max_parallel_maintenance_workers=0 -c maintenance_work_mem=256MB' \
    "$BENCH_IMAGE" "$@"
}
k6() { # OUT RATE DURATION CACHE [WRITE_SECONDS] [COOKIE_FILE]; exit code in OUT.exit
  local out=$1 code=0
  docker run --rm --name "$project-k6" --network host --cpuset-cpus "$k6_cpus" \
    --user "$(id -u):$(id -g)" -v "$PWD/bench:/bench:ro" -v "$(dirname "$out"):/out" \
    -e RATE="$2" -e DURATION="$3" -e CACHE="$4" -e WRITE_SECONDS="${5:-0}" -e COOKIE_FILE="${6:-}" \
    "$k6_image" run -q --summary-export "/out/$(basename "$out").json" /bench/search.js \
    2>&1 | tee "$out.txt" || code=$?
  echo "$code" >"$out.exit"
  # 99 means that a threshold failed: a miss, not a broken run.
  [[ $code == 0 || $code == 99 ]] && test -s "$out.json"
}
busy_jiffies() { # of the whole machine, of the server CPUs 0-1, and of CPUs 4-7
  awk '/^cpu/{ b = $2 + $3 + $4 + $7 + $8 + $9 }
    $1 == "cpu" { all = b } $1 ~ /^cpu[01]$/ { server += b } $1 ~ /^cpu[4-7]$/ { client += b }
    END { print all, server + 0, client + 0 }' /proc/stat
}
busy_cpus() { # the same three as mean busy CPUs over $1 seconds
  local a; a=$(busy_jiffies); sleep "$1"
  echo "$a $(busy_jiffies)" | awk -v s="$1" -v hz="$(getconf CLK_TCK)" \
    '{ printf "%.2f %.2f %.2f\n", ($4 - $1) / hz / s, ($5 - $2) / hz / s, ($6 - $3) / hz / s }'
}
require_quiet() {
  local busy; busy=$(busy_cpus 10); busy=${busy%% *}
  echo "before: load $(cut -d' ' -f1-3 /proc/loadavg), busy CPUs $busy (limit $quiet)"
  awk -v b="$busy" -v q="$quiet" 'BEGIN { exit b > q }' ||
    { echo "NOT STARTED: other work is using this machine"; return 4; }
}
sample() { # every few seconds: "host" with the output of busy_cpus, and "NAME CPU% MEMORY" for each bench container
  while :; do
    echo "host $(busy_cpus 3)"
    docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' |
      grep "^$project-" || true
  done
}
usage_summary() {
  awk -v q="$quiet" -v k6_cpus="$k6_cpus" '
    $1 == "host" { host += $2; server += $3; client += $4; n++; next }
    { cpu = $2 + 0; mem = $3 + 0; if ($3 ~ /GiB/) mem *= 1024
      c[$1]++; sum[$1] += cpu; all += cpu
      if ($1 ~ /-k6$/) load += cpu
      if (cpu > hi[$1]) hi[$1] = cpu
      if (mem > m[$1]) m[$1] = mem }
    END {
      for (k in c) printf "%s: CPU mean %.0f%% max %.0f%%, memory max %.0f MiB\n", k, sum[k] / c[k], hi[k], m[k]
      other = host / n - all / n / 100
      printf "other work: mean %.2f CPUs (limit %s) => %s\n", other, q, (other > q ? "INVALID RUN" : "valid run")
      if (k6_cpus == "4-7")
        printf "other work on CPUs 0-1: mean %.2f, on CPUs 4-7: mean %.2f\n",
          (server / n - (all - load) / n / 100), (client / n - load / n / 100)
    }' "$1" | sort
}
start_api() { # SIZE. Ranking config comes from the image; the variables override single values.
  local cid; mkdir -p "$config"
  cid=$(docker create "$BENCH_IMAGE")
  docker cp -q "$cid:/app/config/." "$config/"; docker rm "$cid" >/dev/null
  [[ -z ${VECTOR_MODE:-} ]] || sed -i -E "s/(vector_mode: )[a-z]+/\1$VECTOR_MODE/" "$config/ranking.yaml"
  [[ -z ${SET_ASIDE_BELOW:-} ]] || sed -i -E "s/(set_aside_when_results_below: )[0-9]+/\1$SET_ASIDE_BELOW/" "$config/ranking.yaml"
  [[ -z ${SET_ASIDE_UNIVERSE:-} ]] || sed -i -E "s/(set_aside_universe_k: )[0-9]+/\1$SET_ASIDE_UNIVERSE/" "$config/ranking.yaml"
  chmod 755 "$config"; chmod a+r "$config"/*.yaml  # the API runs as another user
  BENCH_DB=$(database "$1") "${compose[@]}" up -d --force-recreate --no-deps --wait bench-api
}
api_log() { "${compose[@]}" logs --no-log-prefix --since "$1" bench-api; }

case "${1:-}" in
up) "${compose[@]}" up -d --wait db ;;
load)
  tool load python -m ranker.spike.bench_synth --target-dsn "$(dsn ranker_3k_bench)" --bases 3000 --seed 7 | tail -n1
  tool load python -m ranker.spike.bench_synth --target-dsn "$(dsn ranker_synthsrc_bench)" --bases 2000 --seed 7 | tail -n1
  tool load python -m ranker.spike.bench_clone --source-dsn "$(dsn ranker_synthsrc_bench)" \
    --target-dsn "$(dsn ranker_bench)" --factor 23 --jitter 0.3 --seed 7 | tail -n1
  # Otherwise autovacuum starts by itself in the middle of a run.
  for size in 3k 46k; do psql -d "$(database $size)" -c "VACUUM (ANALYZE)"; done
  ;;
image)
  sha=$(git rev-parse "$2^{commit}")
  git archive --format=tar "$2:backend" |
    docker build -t "$3" --label "org.opencontainers.image.revision=$sha" -
  ;;
api) start_api "${2:-46k}" ;;
seed) # SIZE [seed_profile.py options]
  db=$(database "$2")
  tool seed python /bench/seed_profile.py --dsn "$(dsn "$db")" --cookie /config/profile.cookie "${@:3}" | tail -n1
  ;;
logs-report) # SIZE [options]
  db=$(database "$2")
  tool report sh -c 'DATABASE_URL=$1; export DATABASE_URL; shift; exec python -m ranker.cli logs-report "$@"' \
    sh "$(dsn "$db")" "${@:3}" | tail -n1
  ;;
s1)
  out=$(realpath "$2")
  tool s1 python -m ranker.spike.bench_explain --dsn "$(dsn ranker_bench)" --runs 30 --recall >"$out"
  ;;
k6) k6 "$(realpath "$2")" "${3:-20}" "${4:-5m}" "${5:-cold}" ;;
run) # A|B|C SIZE DIRECTORY [DURATION] [WARMUP]
  scenario=$2 size=$3 duration=${5:-5m} warmup=${6:-60s} write_seconds=0 cookie=
  [[ $scenario == [ABC] ]] || { echo "scenario must be A, B or C" >&2; exit 2; }
  db=$(database "$size")
  mkdir -p "$4"; n=1
  while [[ -e $4/$scenario-$size-$n.env.txt ]]; do n=$((n + 1)); done  # no run is overwritten
  out=$(realpath "$4")/$scenario-$size-$n
  {
    echo "scenario $scenario, $size, attempt $n, $(date -u +%FT%TZ)"
    echo "code $(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$BENCH_IMAGE")"
    echo "jobs $(psql -d "$db" -c "SELECT count(*) FROM jobs WHERE status = 'active' AND canonical_job_id IS NULL")"
    echo "$(awk -F': ' '/model name/{ print $2; exit }' /proc/cpuinfo), $cpus CPUs; API, database and writer on 0-1, k6 on $k6_cpus"
  } | tee "$out.env.txt"
  require_quiet | tee -a "$out.env.txt"
  since=$(date -u +%FT%TZ)
  start_api "$size"
  if [[ $scenario == C ]]; then
    "$0" seed "$size"
    cookie=/bench/.config-local/profile.cookie
  fi
  k6 "$out.warmup" 1 "$warmup" cold 0 "$cookie" >/dev/null
  rm "$out.warmup.txt"
  require_quiet | tee -a "$out.env.txt"
  if [[ $scenario == B ]]; then
    write_seconds=${WRITE_SECONDS:-120}
    start=$(($(date +%s) + 20))
    tool churn python /bench/churn.py --dsn "$(dsn "$db")" --seconds "$write_seconds" \
      --start-at "$start" | tail -n1 >"$out.churn.json" &
    churn=$!
    sleep $((start - $(date +%s)))
  fi
  echo "k6 started $(date -u +%FT%TZ)" | tee -a "$out.env.txt"
  sample >"$out.usage" & sampler=$!
  trap 'kill "$sampler" 2>/dev/null || true' EXIT
  k6_ok=0; k6 "$out" 20 "$duration" cold "$write_seconds" "$cookie" || k6_ok=$?
  kill "$sampler"; wait "$sampler" 2>/dev/null || true
  [[ $scenario != B ]] || wait "$churn"
  {
    echo "k6 ended $(date -u +%FT%TZ), exit code $(cat "$out.exit"), load $(cut -d' ' -f1-3 /proc/loadavg)"
    usage_summary "$out.usage"
    docker inspect -f 'API: restarts {{.RestartCount}}, out of memory {{.State.OOMKilled}}' "$("${compose[@]}" ps -q bench-api)"
    echo "index rebuilds and warnings in the API log:"
    # `|| true`: a quiet log is not an error.
    api_log "$since" | grep projection_ready || true
    api_log "$since" | grep -E '"level": "(warning|error|critical)"' |
      grep -oE '"event": "[^"]*"' | sort | uniq -c || true
  } | tee -a "$out.env.txt"
  rm "$out.usage"
  exit "$k6_ok"
  ;;
down)
  "${compose[@]}" down -v
  rm -rf "$config"
  ;;
*)
  echo "Usage: $0 up|load|image REF TAG|api [SIZE]|seed SIZE|logs-report SIZE|run A|B|C SIZE DIR|s1 OUT|k6 OUT [RATE DURATION CACHE]|down" >&2
  exit 2
  ;;
esac
