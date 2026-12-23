#!/usr/bin/env bash
# Nightly encrypted backup: dump -> encrypt -> upload to a private GitHub repository -> prune.
# Runs as the deploy user in /srv/ranker, from cron. Setup and restore: docs/runbook.md.
#
# Only ciphertext reaches the disk, and this machine holds only the public key, so it cannot read
# its own backups. A release stays a draft until every file is uploaded and checked. If anything
# fails before that, the draft is deleted and the exit code is not 0.
set -euo pipefail
shopt -s inherit_errexit
umask 077

readonly FILES=(db.dump.age session-secret.age manifest.json)
readonly MAX_DUMP_BYTES=2040109465 # 1.9 GiB; GitHub refuses files of 2 GiB
readonly SPARE_BYTES=1073741824    # disk space that must stay free for Postgres
readonly RETENTION_DAYS=30
readonly API="${GITHUB_API_URL:-https://api.github.com}"
readonly WORK=.backup-tmp

step=start
draft_id=""

# Prints ids to delete: old backup-* releases, but never the newest complete one, and nothing at
# all when no complete one exists. Same rule as backup-repo/retention.yml.
# shellcheck disable=SC2016
readonly PRUNE_FILTER='
  def complete: .draft == false and
    (["db.dump.age", "manifest.json", "session-secret.age"]
      - [.assets[] | select(.state == "uploaded" and .size > 0) | .name]) == [];
  def at: if .published_at then .published_at | fromdateiso8601
    else (.tag_name | try (strptime("backup-%Y%m%dT%H%M%SZ") | mktime) catch now) end;
  map(select(.tag_name | startswith("backup-"))) as $backups
  | ($backups | map(select(complete)) | max_by(at)) as $newest
  | if $newest == null then error("no complete backup is listed") else $backups[] end
  | select(.id != $newest.id and at < now - $days * 86400)
  | "\(.id) \(.draft) \(.tag_name)"'

dc() { docker compose -f compose.prod.yaml "$@"; }

# Runs a command in the db container; $POSTGRES_USER and $POSTGRES_DB are set there.
in_db() { dc exec -T db sh -c "$1"; }

conf() { sed -n "s/^$1=//p" backup.env | tail -n1 | tr -d "\r\"' "; }

die() {
  echo "$*" >&2
  exit 1
}

# api METHOD URL [curl options]: the answer goes to $WORK/response. The token is only in a file.
api() {
  local method="$1" url="$2" code
  shift 2
  code="$(curl -sS -X "$method" -H "@$WORK/auth" -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" --connect-timeout 20 --speed-limit 1000 --speed-time 60 \
    -o "$WORK/response" -w '%{http_code}' "$@" "$url")" || return 1
  if [[ "$code" != 2* ]]; then
    echo "GitHub answered HTTP $code: $(jq -r '.message // empty' "$WORK/response" 2>/dev/null | head -c 200)" >&2
    return 1
  fi
}

cleanup() {
  local rc=$?
  trap - EXIT
  set +e
  if [ -n "$draft_id" ]; then
    api DELETE "$RELEASES/$draft_id" --retry 3 ||
      echo "could not delete the unfinished draft; it does not count as a backup" >&2
  fi
  rm -rf "$WORK"
  [ "$rc" -eq 0 ] || echo "backup FAILED utc=$(date -u +%FT%TZ) step=$step exit=$rc" >&2
  exit "$rc"
}

read_config() {
  [ -f backup.env ] || die "backup.env is missing; copy it from deploy/backup.env.example"
  (((8#$(stat -c %a backup.env) & 8#077) == 0)) || die "backup.env can be read by others: chmod 600 backup.env"
  local repo token
  repo="$(conf BACKUP_REPO)"
  token="$(conf BACKUP_TOKEN)"
  AGE_RECIPIENT="$(conf AGE_RECIPIENT)"
  [[ "$repo" =~ ^[A-Za-z0-9-]+/[A-Za-z0-9._-]*[A-Za-z0-9_-]$ ]] || die "BACKUP_REPO must be owner/name"
  [[ "$token" =~ ^[A-Za-z0-9_]+$ ]] || die "BACKUP_TOKEN is missing or malformed"
  [[ "$AGE_RECIPIENT" =~ ^age1[0-9a-z]+$ ]] || die "AGE_RECIPIENT must be the public key (age1...)"
  grep -q '^SESSION_SECRET=.' .env || die "SESSION_SECRET is missing from .env"
  printf 'Authorization: Bearer %s\n' "$token" > "$WORK/auth"
  RELEASES="$API/repos/$repo/releases"
  REFS="$API/repos/$repo/git/refs/tags"
}

read_facts() {
  # shellcheck disable=SC2016
  in_db 'psql -X -A -t -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > "$WORK/facts.json" <<'SQL'
SELECT json_build_object(
  'alembic_revision', (SELECT version_num FROM alembic_version),
  'server_version', current_setting('server_version'),
  'database_bytes', pg_database_size(current_database()),
  'row_counts', json_build_object(
    'jobs', (SELECT count(*) FROM jobs),
    'users', (SELECT count(*) FROM users),
    'search_logs', (SELECT count(*) FROM search_logs)));
SQL
  local need free
  need="$(jq -e '.database_bytes' "$WORK/facts.json")"
  [[ "$need" =~ ^[0-9]{1,15}$ ]] || die "the database size is not a number"
  free="$(df --output=avail -B1 . | tail -n1)"
  ((free > need + SPARE_BYTES)) || die "not enough free disk: $free bytes, need $((need + SPARE_BYTES))"
}

# The dump is read back by pg_restore while it is made. We cannot decrypt the result later, and a
# cut-off dump would otherwise look fine until the day it is needed.
dump() {
  local check
  mkfifo "$WORK/check"
  in_db 'exec nice -n 10 pg_restore -f /dev/null' < "$WORK/check" 9>&- &
  check=$!
  # shellcheck disable=SC2016
  in_db 'exec nice -n 10 pg_dump -Fc --no-owner --lock-wait-timeout=60s -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < /dev/null |
    tee "$WORK/check" | age -r "$AGE_RECIPIENT" > "$WORK/db.dump.age"
  wait "$check"
  dump_bytes="$(stat -c %s "$WORK/db.dump.age")"
  ((dump_bytes <= MAX_DUMP_BYTES)) || die "the encrypted dump is $dump_bytes bytes, over the $MAX_DUMP_BYTES limit"
}

write_manifest() {
  local name
  for name in db.dump.age session-secret.age; do
    jq -n --arg name "$name" --arg sha "$(sha256sum < "$WORK/$name" | cut -d ' ' -f1)" \
      --argjson bytes "$(stat -c %s "$WORK/$name")" '{($name): {sha256: $sha, bytes: $bytes}}'
  done | jq -s --arg at "$started_at" --slurpfile facts "$WORK/facts.json" \
    '{format: 1, created_at: $at} + $facts[0] + {files: add}' > "$WORK/manifest.json"
}

publish() {
  local upload_url name expected
  api POST "$RELEASES" --data-binary "{\"tag_name\":\"$tag\",\"name\":\"$tag\",\"draft\":true}"
  draft_id="$(jq -er '.id | numbers' "$WORK/response")"
  upload_url="$(jq -er '.upload_url | sub("\\{.*$"; "")' "$WORK/response")"
  for name in "${FILES[@]}"; do
    # -T streams the file; --data-binary would load all of it into memory.
    api POST "$upload_url?name=$name" -T "$WORK/$name" -H "Content-Type: application/octet-stream"
  done

  step=verify
  expected="$(for name in "${FILES[@]}"; do
    jq -n --arg name "$name" --arg sha "$(sha256sum < "$WORK/$name" | cut -d ' ' -f1)" \
      --argjson size "$(stat -c %s "$WORK/$name")" '{name: $name, size: $size, digest: "sha256:\($sha)"}'
  done | jq -s 'sort_by(.name)')"
  api GET "$RELEASES/$draft_id" --retry 3
  # GitHub reports a digest for each asset. If it ever stops, the size check still applies.
  jq -e --argjson expected "$expected" '
    (.assets | sort_by(.name)) as $got
    | all($got[]; .state == "uploaded") and
      ([$got, $expected] | transpose
        | all(.[0].name == .[1].name and .[0].size == .[1].size and
              (.[0].digest // .[1].digest) == .[1].digest))' "$WORK/response" > /dev/null ||
    die "the uploaded files do not match the local ones"

  step=publish
  api PATCH "$RELEASES/$draft_id" --retry 3 --data-binary '{"draft":false}'
  jq -e '.draft == false' "$WORK/response" > /dev/null || die "GitHub did not publish the release"
  draft_id=""
}

prune() {
  local page=1 id draft old
  : > "$WORK/pages"
  while :; do
    api GET "$RELEASES?per_page=100&page=$page" --retry 3
    cat "$WORK/response" >> "$WORK/pages"
    [ "$(jq length "$WORK/response")" -eq 100 ] || break
    page=$((page + 1))
  done
  jq -rs --argjson days "$RETENTION_DAYS" "add | $PRUNE_FILTER" "$WORK/pages" > "$WORK/old"
  while read -r id draft old; do
    api DELETE "$RELEASES/$id" --retry 3
    [ "$draft" = true ] || api DELETE "$REFS/$old" --retry 3
    pruned=$((pruned + 1))
  done < "$WORK/old"
}

main() {
  cd "$(dirname "$0")"
  exec 9> .backup.lock
  flock -n 9 || die "another backup is running; nothing done"

  trap cleanup EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
  rm -rf "$WORK" # left over if an earlier run was killed
  mkdir "$WORK"

  local started_at tag dump_bytes pruned=0
  started_at="$(date -u +%FT%TZ)"
  tag="backup-$(date -u -d "$started_at" +%Y%m%dT%H%M%SZ)"

  step=config
  read_config
  step=database
  read_facts
  step=dump
  dump
  step=session-secret
  grep '^SESSION_SECRET=' .env | tail -n1 | age -r "$AGE_RECIPIENT" > "$WORK/session-secret.age"
  step=manifest
  write_manifest
  step=upload
  publish
  step="prune (the new backup $tag is safe)"
  prune
  echo "backup ok utc=$started_at tag=$tag dump_bytes=$dump_bytes pruned=$pruned seconds=$SECONDS"
}

# Everything is in functions, so replacing this file during a run (a deploy does) is harmless.
main "$@"
exit
