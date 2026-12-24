#!/usr/bin/env bash
# Pull -> migrate -> up --wait -> caddy reload -> prune. Shared by CD and `make deploy`.
# Usage: IMAGE_TAG=<tag> ./deploy.sh
# To go back to an older image add SKIP_MIGRATE=1: it does not know the newer migrations and
# `alembic upgrade head` would stop the rollback.
set -euo pipefail
cd "$(dirname "$0")"

: "${IMAGE_TAG:?IMAGE_TAG must be set}"

dc() { docker compose -f compose.prod.yaml "$@"; }

# Replace or append KEY=VALUE in .env using a temp file + mv.
set_env() {
  local key="$1" value="$2" tmp
  tmp="$(mktemp .env.XXXXXX)"
  if grep -q "^${key}=" .env; then
    grep -v "^${key}=" .env > "$tmp" || true
  else
    cat .env > "$tmp"
  fi
  printf '%s=%s\n' "$key" "$value" >> "$tmp"
  chmod 600 "$tmp"
  mv "$tmp" .env
}

PREVIOUS_IMAGE_TAG="$(grep '^IMAGE_TAG=' .env | tail -n1 | cut -d= -f2- || true)"
if [ -n "$PREVIOUS_IMAGE_TAG" ]; then
  set_env PREVIOUS_IMAGE_TAG "$PREVIOUS_IMAGE_TAG"
fi
set_env IMAGE_TAG "$IMAGE_TAG"

# Named, so that a failed download of a monitoring image cannot stop a release.
APP=(db api worker web caddy)

dc pull "${APP[@]}"
dc up -d --wait db
# Migrate BEFORE the new api starts so readyz passes on first boot.
if [ "${SKIP_MIGRATE:-0}" != 1 ]; then
  dc run --rm api alembic upgrade head
fi
dc up -d --wait --wait-timeout 240 --remove-orphans "${APP[@]}"
# Bind-mounted Caddyfile edits are otherwise never applied.
dc exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile

# --- monitoring: any failure here is a warning, the release above is already live ---

# Grafana reads the password only when it creates its database, so an existing file is kept.
grafana_password() {
  [ -s grafana.env ] && return 0
  local tmp password
  password="$(openssl rand -hex 24)" && tmp="$(mktemp grafana.env.XXXXXX)" || return 1
  printf 'GF_SECURITY_ADMIN_PASSWORD=%s\n' "$password" > "$tmp" &&
    chmod 600 "$tmp" && mv "$tmp" grafana.env
}

# Adds the one-minute job once. Stops when the crontab cannot be read, because writing it back
# would then delete the nightly backup.
memory_cron() {
  local current line="* * * * * cd $PWD && ./container-memory.sh >/dev/null 2>&1"
  if ! current="$(crontab -l 2>&1)"; then
    [[ "$current" == *"no crontab for"* ]] || return 1
    current=""
  fi
  grep -qxF "$line" <<< "$current" && return 0
  { grep -v 'container-memory\.sh' <<< "$current" | sed '/^$/d'; printf '%s\n' "$line"; } | crontab -
}

monitoring() {
  local services=(prometheus grafana node-exporter) bounded=(timeout 300 docker compose -f compose.prod.yaml)
  mkdir -p textfile || return 1
  grafana_password || return 1
  "${bounded[@]}" pull "${services[@]}" || return 1
  # Recreated every time: Compose does not notice a changed config file.
  "${bounded[@]}" up -d --no-deps --force-recreate "${services[@]}" || return 1
  memory_cron
}

monitoring || echo "WARNING: monitoring was not updated. The site itself is deployed. See docs/operations/monitoring.md" >&2
docker image prune -f

echo "Deployed IMAGE_TAG=${IMAGE_TAG}. Rollback: SKIP_MIGRATE=1 IMAGE_TAG=${PREVIOUS_IMAGE_TAG:-<previous>} ./deploy.sh"
