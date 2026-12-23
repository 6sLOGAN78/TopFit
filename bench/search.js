// Spike S3: k6 load test for GET /api/jobs/search at a constant 20 rps.
//
//   docker run --rm --network host -v "$PWD/bench:/bench:ro" \
//     -e BASE_URL=http://127.0.0.1:8100 grafana/k6:<pinned> run /bench/search.js
//
// Thresholds are code: the run exits non-zero when p95 >= 300 ms or >= 1% of requests fail.
// It also stops early when more than 20% of requests fail after the first 30 seconds.
// It runs only against this machine over plain http, so it cannot reach the public site.
// Env: BASE_URL (default http://127.0.0.1:8100), RATE (20), DURATION (5m),
//      CACHE=cold|warm (default cold),
//      COOKIE_FILE (session cookie from seed_profile.py: measures personal ranking),
//      WRITE_SECONDS (churn.py writes for this long from the start: reports the latency of that
//      window, of the 30 seconds after it, and of the rest separately).
// cold appends a random letters-only word so the in-process query-embedding LRU never hits
// (worst case: every request pays a fastembed call). warm sends the queries verbatim, so after
// the first pass over the 200+ queries the embedding is cached (the repeat-query case).
import http from 'k6/http';
import { check } from 'k6';
import exec from 'k6/execution';
import { SharedArray } from 'k6/data';
import { Counter } from 'k6/metrics';

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8100';
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(BASE_URL)) {
  throw new Error('refused: BASE_URL must be http://127.0.0.1 or http://localhost, never a public site');
}
const RATE = parseInt(__ENV.RATE || '20', 10);
const DURATION = __ENV.DURATION || '5m';
const COLD = (__ENV.CACHE || 'cold') !== 'warm';

const COOKIE = __ENV.COOKIE_FILE ? open(__ENV.COOKIE_FILE).trim() : '';
const WRITE_SECONDS = parseInt(__ENV.WRITE_SECONDS || '0', 10);
const WINDOWS = WRITE_SECONDS ? ['writes', 'recovery', 'after'] : [];

const queries = new SharedArray('queries', () =>
  open('./queries.txt')
    .split('\n')
    .map((l) => l.trim())
    .filter((l) => l.length > 0 && !l.startsWith('#')),
);

const degraded = new Counter('search_degraded_responses');
const emptyResults = new Counter('search_empty_results');

export const options = {
  scenarios: {
    search: {
      executor: 'constant-arrival-rate',
      rate: RATE,
      timeUnit: '1s',
      duration: DURATION,
      preAllocatedVUs: 40,
      maxVUs: 100,
    },
  },
  thresholds: {
    http_req_duration: ['p(95)<300'],
    http_req_failed: [
      'rate<0.01',
      { threshold: 'rate<=0.2', abortOnFail: true, delayAbortEval: '30s' },
    ],
    checks: ['rate>0.99'],
    // Always true: k6 reports a tagged metric only when it has a threshold.
    ...Object.fromEntries(WINDOWS.map((w) => [`http_req_duration{window:${w}}`, ['max>=0']])),
  },
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

function nonce() {
  const letters = 'abcdefghijklmnopqrstuvwxyz';
  let out = '';
  for (let i = 0; i < 8; i++) out += letters[Math.floor(Math.random() * letters.length)];
  return out;
}

function currentWindow() {
  if (!WRITE_SECONDS) return 'all';
  const elapsed = (Date.now() - exec.scenario.startTime) / 1000;
  if (elapsed < WRITE_SECONDS) return 'writes';
  return elapsed < WRITE_SECONDS + 30 ? 'recovery' : 'after';
}

export default function () {
  let q = queries[Math.floor(Math.random() * queries.length)];
  if (COLD) q = `${q} ${nonce()}`;
  const res = http.get(`${BASE_URL}/api/jobs/search?q=${encodeURIComponent(q)}`, {
    tags: { name: 'GET /api/jobs/search', window: currentWindow() },
    cookies: COOKIE ? { rk_session: COOKIE } : {},
  });
  let body = null;
  try {
    body = res.json();
  } catch (_) {
    body = null;
  }
  const items = body && Array.isArray(body.items) ? body.items : null;
  check(res, {
    'status is 200': (r) => r.status === 200,
    'has items array': () => items !== null,
  });
  // A refused cookie would silently measure guest search.
  if (COOKIE) {
    check(res, {
      'is personal': () => items !== null && items.every((item) => item.fit_label !== null),
    });
  }
  if (body && body.degraded === true) degraded.add(1);
  if (items && items.length === 0) emptyResults.add(1);
}
