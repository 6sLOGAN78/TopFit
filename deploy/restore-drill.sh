#!/usr/bin/env bash
# Proves that a backup can be restored: decrypts it, restores it into a throwaway database, compares
# it with its manifest and starts the app on it. Needs Docker, age, jq and curl. Runs on any machine
# except the production server, because it needs the private key.
#
# Usage: restore-drill.sh --backup <folder|release tag> --image <api image> --identity <key file>
#                         [--repo <owner/name>]
#   --backup    folder with db.dump.age, session-secret.age and manifest.json, or a release tag,
#               which is downloaded with gh into a folder of that name and left there
#   --image     the api image to start, for example the one production runs now
#   --identity  path of the age private key; its content is never printed
#   --repo      private backup repository, needed only with a release tag
set -euo pipefail
shopt -s inherit_errexit
umask 077

readonly DB_IMAGE=pgvector/pgvector:0.8.7-pg18-trixie # same as compose.prod.yaml
readonly TOLERANCE_PERCENT=2

# Global, because the exit trap needs them after main has returned.
run="" step="" password="" secret=""

die() {
  echo "$*" >&2
  exit 1
}

usage() {
  sed -n 's/^# \{0,1\}//; 6,12p' "$0" >&2
  exit 2
}

lap() { # prints the time since the previous call
  printf '  %-38s %4d s\n' "$1" "$((SECONDS - lap_start))"
  lap_start=$SECONDS
}

exists() { docker "$1" inspect "$2" > /dev/null 2>&1; }

# Removes only what this run named. The names contain 64 random bits, so they cannot belong to
# anything else.
cleanup() {
  local rc=$? name left=0
  trap - EXIT
  set +e
  for name in "$run-api" "$run-db"; do
    if exists container "$name"; then docker rm -f "$name" > /dev/null; fi
    if exists container "$name"; then left=1; fi
  done
  if exists network "$run"; then docker network rm "$run" > /dev/null; fi
  if exists volume "$run"; then docker volume rm "$run" > /dev/null; fi
  if exists volume "$run"; then left=1; fi
  if [ "$left" -eq 0 ]; then
    echo "Restored copy removed."
  else
    echo "WARNING: restored data is still here. Remove it by hand: $run-api, $run-db, volume $run" >&2
    rc=1
  fi
  if [ "$rc" -eq 0 ]; then echo "DRILL PASSED in $SECONDS s"; else echo "DRILL FAILED at: $step" >&2; fi
  exit "$rc"
}

manifest() { jq -er "$1" "$dir/manifest.json"; }

decrypt() { age -d -i "$identity" "$dir/$1"; }

query() { docker exec "$run-db" psql -X -A -t -v ON_ERROR_STOP=1 -U ranker -d ranker -c "$1"; }

check_files() {
  local name
  for name in db.dump.age session-secret.age manifest.json; do
    [ -s "$dir/$name" ] || die "$name is missing or empty in $dir"
  done
  for name in db.dump.age session-secret.age; do
    [ "$(sha256sum < "$dir/$name" | cut -d ' ' -f1)" = "$(manifest ".files[\"$name\"].sha256")" ] ||
      die "$name does not match its checksum: the file is damaged or incomplete"
  done
}

restore() {
  local tries=0
  docker network create "$run" > /dev/null
  docker volume create "$run" > /dev/null
  # No published port: only the api container and docker exec can reach this database.
  POSTGRES_PASSWORD="$password" docker run -d --name "$run-db" --network "$run" --shm-size 256m \
    -v "$run:/var/lib/postgresql" -e POSTGRES_PASSWORD -e POSTGRES_USER=ranker \
    -e POSTGRES_DB=ranker "$DB_IMAGE" > /dev/null
  # Over TCP, because the image first runs a temporary server that listens only on the socket.
  until docker exec "$run-db" pg_isready -q -h 127.0.0.1 -U ranker -d ranker; do
    tries=$((tries + 1))
    ((tries < 180)) || die "the database did not start"
    sleep 1
  done
  lap "start an empty database"
  # Only the first line of each error is shown: the following lines can quote table rows.
  decrypt db.dump.age |
    docker exec -i "$run-db" pg_restore --exit-on-error --no-owner -U ranker -d ranker 2>&1 |
    sed -n '/^pg_restore: /p'
  lap "decrypt and restore"
  query ANALYZE > /dev/null
  lap "ANALYZE"
}

compare() {
  local table expected actual diff
  expected="$(manifest .alembic_revision)"
  actual="$(query 'SELECT version_num FROM alembic_version')"
  [ "$actual" = "$expected" ] || die "database revision is '$actual', the manifest says '$expected'"
  echo "  revision $actual"
  for table in jobs users search_logs; do
    expected="$(manifest ".row_counts.$table")"
    actual="$(query "SELECT count(*) FROM $table")"
    echo "  $table: $actual rows, manifest $expected"
    diff=$((actual > expected ? actual - expected : expected - actual))
    ((diff * 100 <= expected * TOLERANCE_PERCENT)) || die "$table differs by more than $TOLERANCE_PERCENT%"
  done
}

start_app() {
  local tries=0 url
  # LLM_PROVIDER=fake: the restored user data is never sent to a model.
  DATABASE_URL="postgresql+psycopg://ranker:$password@$run-db:5432/ranker" SESSION_SECRET="$secret" \
    docker run -d --name "$run-api" --network "$run" -p 127.0.0.1::8000 -e DATABASE_URL \
    -e SESSION_SECRET -e LLM_PROVIDER=fake -e COOKIE_SECURE=false "$image" > /dev/null
  url="http://$(docker port "$run-api" 8000/tcp | head -n1)/api"
  until curl -fs -m 10 "$url/readyz" 2>/dev/null | jq -e '.status == "ok"' > /dev/null 2>&1; do
    tries=$((tries + 1))
    [ "$(docker container inspect -f '{{.State.Running}}' "$run-api")" = true ] || die "the app stopped at startup"
    ((tries < 180)) || die "the app is not ready"
    sleep 1
  done
  lap "start the app, /api/readyz ok"
  curl -fsS -m 30 "$url/jobs/search?q=software%20engineer" | jq -e '.items | length > 0' > /dev/null ||
    die "a search returned no jobs"
  lap "one search returned jobs"
}

main() {
  local backup="" image="" identity="" repo="" tool
  [ ! -e /srv/ranker ] || die "This is the production server (/srv/ranker exists). The private key must never be here."
  while [ $# -gt 0 ]; do
    [ $# -ge 2 ] || usage
    case "$1" in
      --backup) backup="$2" ;;
      --image) image="$2" ;;
      --identity) identity="$2" ;;
      --repo) repo="$2" ;;
      *) usage ;;
    esac
    shift 2
  done
  [ -n "$backup" ] && [ -n "$image" ] && [ -n "$identity" ] || usage
  [ -r "$identity" ] || die "cannot read the identity file"
  for tool in docker age jq curl; do
    command -v "$tool" > /dev/null || die "$tool is not installed"
  done

  local dir="$backup" lap_start=0
  if [ ! -d "$dir" ]; then
    [[ "$backup" =~ ^backup-[0-9]{8}T[0-9]{6}Z$ ]] || die "$backup is not a folder or a backup tag"
    [ -n "$repo" ] || die "--repo is needed to download $backup"
    gh release download "$backup" -R "$repo" -D "$dir"
    echo "Encrypted copy kept in $dir. Delete it within 30 days."
    lap "download"
  fi

  run="ranker-drill-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
  password="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  trap cleanup EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
  step="checksums"
  check_files
  step="decrypt with this key"
  secret="$(decrypt session-secret.age | sed -n 's/^SESSION_SECRET=//p')"
  [ -n "$secret" ] || die "session-secret.age has no SESSION_SECRET line"
  echo "Backup of $(manifest .created_at), PostgreSQL $(manifest .server_version), dump $(manifest '.files["db.dump.age"].bytes') bytes"
  lap "checksums, key and SESSION_SECRET"

  step="restore"
  restore
  step="compare with the manifest"
  compare
  step="start the app"
  start_app
}

main "$@"
exit
