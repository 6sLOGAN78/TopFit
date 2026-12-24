#!/usr/bin/env bash
# HTTPS smoke test: readyz, one real search, pgvector/embedding checks, cookie round-trip, redirect,
# and that metrics and Grafana are not open to strangers. Grafana being down is only a warning.
# Usage: smoke.sh <host>
set -euo pipefail

host="${1:?usage: smoke.sh <host>}"
fail=0
tmp="$(mktemp -d)"
cleanup() {
  rm -f "$tmp/readyz.json" "$tmp/jar" "$tmp/ping1.json" "$tmp/ping2.json" "$tmp/search.json" "$tmp/metrics"
  rmdir "$tmp"
}
trap cleanup EXIT

check() {
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then
    echo "PASS: $name"
  else
    echo "FAIL: $name"
    fail=1
  fi
}

curl -fsS --retry 12 --retry-delay 5 --retry-all-errors "https://$host/api/readyz" -o "$tmp/readyz.json" || true
check "readyz status ok" jq -e '.status == "ok"' "$tmp/readyz.json"
check "pgvector ok and embedding dim 384" jq -e '.checks.pgvector.ok and .checks.embedding.dim == 384' "$tmp/readyz.json"

curl -fsS "https://$host/api/jobs/search?q=software%20engineer" -o "$tmp/search.json" || true
check "one search returns items" jq -e '(.items | length) > 0 and (.degraded | type == "boolean")' "$tmp/search.json"

curl -fsS -c "$tmp/jar" -b "$tmp/jar" "https://$host/api/session/ping" -o "$tmp/ping1.json" || true
curl -fsS -c "$tmp/jar" -b "$tmp/jar" "https://$host/api/session/ping" -o "$tmp/ping2.json" || true
check "cookie round-trip" jq -e '.cookie_received == true' "$tmp/ping2.json"

http_code="$(curl -sS -o /dev/null -w '%{http_code}' "http://$host/" || true)"
if [ "$http_code" = "301" ] || [ "$http_code" = "308" ]; then
  echo "PASS: http redirects to https ($http_code)"
else
  echo "FAIL: http redirect (got $http_code)"
  fail=1
fi

https_code="$(curl -sS -o /dev/null -w '%{http_code}' "https://$host/" || true)"
if [ "$https_code" = "200" ]; then
  echo "PASS: https / returns 200"
else
  echo "FAIL: https / (got $https_code)"
  fail=1
fi

# Prometheus text starts its lines with "# HELP".
curl -sS "https://$host/metrics" -o "$tmp/metrics" || true
if grep -q '^# HELP' "$tmp/metrics" 2>/dev/null; then
  echo "FAIL: /metrics is public"
  fail=1
else
  echo "PASS: /metrics is not public"
fi

status() { curl -sS --max-time 10 -o /dev/null -w '%{http_code}' "$@" || true; }
grafana="https://$host/grafana"
# It starts after the app, so give it a minute.
for _ in $(seq 12); do
  login_page="$(status "$grafana/login")"
  [ "$login_page" = "200" ] && break
  sleep 5
done
if [ "$login_page" != "200" ]; then
  echo "WARNING: Grafana does not answer (got $login_page). See docs/operations/monitoring.md"
else
  echo "PASS: Grafana shows its login page"
  anonymous="$(status "$grafana/api/search")"
  if [ "$anonymous" = "401" ]; then
    echo "PASS: Grafana needs a login"
  else
    echo "FAIL: Grafana answers without a login (got $anonymous)"
    fail=1
  fi
  default="$(status -H 'Content-Type: application/json' -d '{"user":"admin","password":"admin"}' "$grafana/login")"
  if [ "$default" = "200" ]; then
    echo "FAIL: Grafana accepts the default password"
    fail=1
  else
    echo "PASS: Grafana refuses the default password"
  fi
fi

exit "$fail"
