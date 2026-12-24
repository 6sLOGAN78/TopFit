#!/usr/bin/env bash
# Writes the memory of each container of this Compose project for node-exporter (ADR 0008).
# Runs every minute from the deploy user's crontab, so nothing needs the Docker socket all day.
# Counts what cannot be freed at once (as `docker stats` does): file cache is left out, or
# Postgres would always look full.
set -euo pipefail
cd "$(dirname "$0")"

root="${CGROUP_ROOT:-/sys/fs/cgroup/system.slice}"
out=textfile/containers.prom
tmp="$(mktemp textfile/.containers.XXXXXX)"
trap 'rm -f "$tmp"' EXIT

{
  echo "# HELP container_memory_bytes Memory in use, without file cache."
  echo "# TYPE container_memory_bytes gauge"
  docker ps --no-trunc \
    --filter "label=com.docker.compose.project.working_dir=$PWD" \
    --filter "label=com.docker.compose.oneoff=False" \
    --format '{{.ID}} {{.Label "com.docker.compose.service"}}' |
    while read -r id name; do
      group="$root/docker-$id.scope"
      # A container may stop while this runs.
      used="$(cat "$group/memory.current" 2>/dev/null)" || continue
      cache="$(awk '$1 == "inactive_file" {print $2}' "$group/memory.stat" 2>/dev/null)" || cache=0
      printf 'container_memory_bytes{name="%s"} %d\n' "$name" "$((used - ${cache:-0}))"
    done
} > "$tmp"
chmod 644 "$tmp"
mv "$tmp" "$out" # in one step, so node-exporter never reads half a file
