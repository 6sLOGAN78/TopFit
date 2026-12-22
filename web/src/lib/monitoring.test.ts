import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { sentryBuildOptions } from "../../next.config";
import { initClientSentry, initOptions, scrubEvent } from "@/instrumentation-client";
import { proxy } from "@/proxy";

const TOKEN = "CANARY_TOKEN_eyJhbGciOiJIUzI1NiJ9.c2VjcmV0";
const EMAIL = "canary.person@example.com";
const RESUME = "CANARY_RESUME Senior engineer at Acme, built Kafka pipelines";
const COOKIE = "CANARY_COOKIE_session_9f8e";
const QUERY = "CANARY_QUERY_salary";
const CANARIES = [TOKEN, EMAIL, RESUME, COOKIE, QUERY];

const MESSAGE = [
  `Authorization: Bearer ${TOKEN} rejected for ${EMAIL}`,
  RESUME,
  // Resume lines that a stack parser can mistake for frames.
  `    at ${RESUME} (${EMAIL})`,
  `    at canary (https://x.test/${TOKEN}.js:1:1)`,
].join("\n");

type Event = Parameters<typeof scrubEvent>[0];

function seeded(): Event {
  return {
    type: undefined,
    event_id: "abc",
    message: MESSAGE,
    logentry: { message: MESSAGE, params: [EMAIL] },
    transaction: `/feed?q=${QUERY}`,
    server_name: EMAIL,
    request: {
      url: `https://app.test/feed?q=${QUERY}&t=${TOKEN}#${EMAIL}`,
      method: "GET",
      cookies: { session: COOKIE },
      headers: { authorization: `Bearer ${TOKEN}` },
      data: RESUME,
      query_string: `q=${QUERY}`,
    },
    user: { email: EMAIL, ip_address: "203.0.113.9" },
    breadcrumbs: [{ message: MESSAGE, data: { url: `/x?q=${QUERY}` } }],
    extra: { resume: RESUME },
    contexts: { state: { token: TOKEN } },
    tags: { email: EMAIL },
    fingerprint: [EMAIL],
    exception: {
      values: [
        {
          type: "TypeError",
          value: MESSAGE,
          mechanism: { type: "generic", data: { token: TOKEN } },
          stacktrace: {
            frames: [
              {
                filename: `https://app.test/_next/static/chunks/a.js?dpl=${QUERY}`,
                abs_path: `https://app.test/a.js?t=${TOKEN}`,
                function: "loadFeed",
                lineno: 3,
                colno: 7,
                vars: { resume: RESUME },
                context_line: RESUME,
              },
              { filename: EMAIL, function: RESUME },
              { filename: `https://x.test/${TOKEN}.js`, function: "canary", lineno: 1 },
              { filename: `/jobs?q=${QUERY}`, function: "inline", lineno: 1 },
            ],
          },
        },
      ],
    },
  };
}

describe("scrubEvent", () => {
  it("serialises without any canary", () => {
    const text = JSON.stringify(scrubEvent(seeded(), {}));
    for (const canary of CANARIES) expect(text).not.toContain(canary);
    expect(text).not.toContain("CANARY");
    expect(text).not.toContain("203.0.113.9");
  });

  it("keeps the type, safe frames, method and route path", () => {
    expect(scrubEvent(seeded(), {})).toEqual({
      event_id: "abc",
      transaction: "/feed",
      request: { url: "/feed", method: "GET" },
      exception: {
        values: [
          {
            type: "TypeError",
            stacktrace: {
              frames: [
                {
                  filename: "https://app.test/_next/static/chunks/a.js",
                  function: "loadFeed",
                  lineno: 3,
                  colno: 7,
                },
              ],
            },
          },
        ],
      },
    });
  });

  it("drops frames forged from a message the SDK truncated", () => {
    const event = seeded();
    event.exception!.values![0].value = "cut";
    const hint = { originalException: new Error(MESSAGE) };
    const text = JSON.stringify(scrubEvent(event, hint));
    expect(text).not.toContain("CANARY");
  });

  it("replaces a type that is not an identifier", () => {
    const event: Event = { type: undefined, exception: { values: [{ type: EMAIL }] } };
    expect(scrubEvent(event, {}).exception).toEqual({ values: [{ type: "Error" }] });
  });
});

describe("initOptions", () => {
  it("collects nothing by default and drops breadcrumbs, sessions and replay", () => {
    const options = initOptions();
    expect(options.beforeSend).toBe(scrubEvent);
    expect(options.beforeBreadcrumb()).toBeNull();
    expect(options.beforeSendTransaction()).toBeNull();
    expect(options.dataCollection).toMatchObject({
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
    });
    expect(options).not.toHaveProperty("tracesSampleRate");
    const names = ["GlobalHandlers", "Replay", "Breadcrumbs", "BrowserSession", "BrowserTracing"];
    expect(options.integrations(names.map((name) => ({ name })))).toEqual([
      { name: "GlobalHandlers" },
    ]);
  });
});

describe("wiring", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("stays inactive without a DSN", () => {
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", undefined);
    expect(initClientSentry()).toBe(false);
  });

  it("tunnels through the same origin", () => {
    expect(sentryBuildOptions.tunnelRoute).toBe("/monitoring");
  });

  it("keeps the production CSP connect-src at 'self'", () => {
    vi.stubEnv("NODE_ENV", "production");
    const response = proxy(new NextRequest("https://app.test/"));
    const directives = response.headers.get("Content-Security-Policy")!.split("; ");
    expect(directives.filter((d) => d.startsWith("connect-src"))).toEqual(["connect-src 'self'"]);
  });
});
