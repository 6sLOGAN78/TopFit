#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
compose=(docker compose -f bench/compose.local.yaml)
base=postgresql+psycopg://bench:bench@127.0.0.1:55432/ranker
export DATABASE_URL=${base}_bench SESSION_SECRET=local-only-benchmark-session-secret-00000000
export EMBEDDER=fastembed EMBED_THREADS=2 LLM_PROVIDER=fake
config=bench/.config-local
case "${1:-}" in
up) "${compose[@]}" up -d --wait db ;;
load)
  cd backend
  export PGOPTIONS='-c max_parallel_maintenance_workers=0 -c maintenance_work_mem=256MB'
  uv run python -m ranker.spike.bench_synth --target-dsn "${base}_synthsrc_bench" --bases 2000 --seed 7 | tail -n1
  uv run python -m ranker.spike.bench_clone --source-dsn "${base}_synthsrc_bench" \
    --target-dsn "$DATABASE_URL" --factor 23 --jitter 0.3 --seed 7 | tail -n1
  ;;
image) git archive --format=tar "$2:backend" | docker build -t "$3" - ;;
api)
  mkdir -p "$config"
  cp backend/config/*.yaml "$config/"
  sed -i -E "s/(vector_mode: ).*/\1${VECTOR_MODE:-exact}/;s/(set_aside_when_results_below: ).*/\1${SET_ASIDE_BELOW:-20}/;s/(set_aside_universe_k: ).*/\1${SET_ASIDE_UNIVERSE:-200}/" "$config/ranking.yaml"
  "${compose[@]}" up -d --force-recreate --no-deps --wait bench-api
  ;;
s1)
  out=$(realpath "$2")
  { uptime; docker stats --no-stream; } >"$out.env.txt"
  cd backend
  uv run python -m ranker.spike.bench_explain --dsn "$DATABASE_URL" --runs 30 --recall >"$out"
  uv run python -c 'import json,sys
for name,plan in json.load(open(sys.argv[1]))["plans"].items(): print(name,plan,sep="\n")' "$out" >"$(dirname "$out")/plans.txt"
  ;;
k6)
  out=$(realpath "$2")
  { uptime; docker stats --no-stream; } >"$out.env.txt"
  code=0
  docker run --rm --network host --cpuset-cpus 4-7 --user "$(id -u):$(id -g)" \
    -v "$PWD/bench:/bench:ro" -v "$(dirname "$out"):/out" \
    -e RATE="${3:-20}" -e DURATION="${4:-5m}" -e CACHE="${5:-cold}" \
    grafana/k6@sha256:3656673de3f30424e8ebcfa46acd9558d83b6a43612d0f668ffeac953950c6c7 \
    run -q --summary-export "/out/$(basename "$out").json" /bench/search.js 2>&1 | tee "$out.txt" || code=$?
  echo "$code" >"$out.exit"
  [[ $code == 0 || $code == 99 ]] && test -s "$out.json"
  ;;
down) "${compose[@]}" down -v && rm -rf "$config" ;;
*) echo "Usage: $0 up|load|image REF TAG|api|s1 OUT|k6 OUT [RATE DURATION CACHE]|down" >&2; exit 2 ;;
esac
