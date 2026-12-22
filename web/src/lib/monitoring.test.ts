import * as Sentry from "@sentry/nextjs";
import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { sentryBuildOptions } from "../../next.config";
import { POST } from "@/app/monitoring/route";
import {
  initClientSentry,
  initOptions,
  scrubEvent,
} from "@/instrumentation-client";
import { proxy } from "@/proxy";

vi.mock("@sentry/nextjs", () => ({
  init: vi.fn(),
  getClient: vi.fn(),
  handleTunnelRequest: vi.fn(async () => new Response("{}")),
  captureRequestError: vi.fn(),
}));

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
    contexts: { custom: { token: TOKEN } },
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
              {
                filename: `https://x.test/${TOKEN}.js`,
                function: "canary",
                lineno: 1,
              },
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

  it("drops forged frames whose URL the SDK rewrote before beforeSend", () => {
    const event: Event = {
      type: undefined,
      exception: {
        values: [
          {
            type: "Error",
            value:
              "x\n    at f (https://x.test/_next/static/CANARY_FILE.js:1:1)",
            stacktrace: {
              frames: [
                { filename: "app:///_next/static/CANARY_FILE.js", lineno: 1 },
              ],
            },
          },
        ],
      },
    };
    expect(JSON.stringify(scrubEvent(event, {}))).not.toContain("CANARY");
  });

  it("replaces a type that is not an identifier", () => {
    const event: Event = {
      type: undefined,
      exception: { values: [{ type: EMAIL }] },
    };
    expect(scrubEvent(event, {}).exception).toEqual({
      values: [{ type: "Error" }],
    });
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
    const names = [
      "GlobalHandlers",
      "Replay",
      "Breadcrumbs",
      "BrowserSession",
      "BrowserTracing",
    ];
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

  it("tunnels through the same origin, not the SDK's header-forwarding route", () => {
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", "http://key@localhost:9999/1");
    expect(initClientSentry()).toBe(true);
    expect(Sentry.init).toHaveBeenCalledWith(
      expect.objectContaining({ tunnel: "/monitoring" }),
    );
    expect(sentryBuildOptions).not.toHaveProperty("tunnelRoute");
  });

  it("keeps the production CSP connect-src at 'self'", () => {
    vi.stubEnv("NODE_ENV", "production");
    const response = proxy(new NextRequest("https://app.test/"));
    const directives = response.headers
      .get("Content-Security-Policy")!
      .split("; ");
    expect(directives.filter((d) => d.startsWith("connect-src"))).toEqual([
      "connect-src 'self'",
    ]);
  });
});

describe("POST /monitoring", () => {
  const request = (body: string) =>
    new Request("https://app.test/monitoring", {
      method: "POST",
      body,
      headers: {
        "x-forwarded-for": "203.0.113.9",
        "user-agent": COOKIE,
        referer: `https://app.test/?q=${QUERY}`,
        cookie: COOKIE,
        authorization: `Bearer ${TOKEN}`,
      },
    });

  afterEach(() => vi.clearAllMocks());

  it("forwards the envelope and no visitor header", async () => {
    vi.mocked(Sentry.getClient).mockReturnValue(
      {} as ReturnType<typeof Sentry.getClient>,
    );
    expect((await POST(request("envelope"))).status).toBe(200);
    const [forwarded] = vi.mocked(Sentry.handleTunnelRequest).mock
      .calls[0] as unknown as [Request];
    expect([...forwarded.headers.keys()].sort()).toEqual([
      "content-length",
      "content-type",
    ]);
    expect(JSON.stringify([...forwarded.headers])).not.toContain("CANARY");
    expect(await forwarded.text()).toBe("envelope");
  });

  it("is absent without a DSN and rejects oversized bodies", async () => {
    vi.mocked(Sentry.getClient).mockReturnValue(undefined);
    expect((await POST(request("envelope"))).status).toBe(404);
    vi.mocked(Sentry.getClient).mockReturnValue(
      {} as ReturnType<typeof Sentry.getClient>,
    );
    expect((await POST(request("x".repeat(200_001)))).status).toBe(413);
    expect(Sentry.handleTunnelRequest).not.toHaveBeenCalled();
  });
});
