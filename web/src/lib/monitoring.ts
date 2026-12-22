// Sentry options and scrubber shared by the browser and the Next server
// (T-05-15-01). Mirrors backend/ranker/observability.py.
import type { ErrorEvent, EventHint } from "@sentry/nextjs";

type Exception = NonNullable<
  NonNullable<ErrorEvent["exception"]>["values"]
>[number];
type Frame = NonNullable<
  NonNullable<Exception["stacktrace"]>["frames"]
>[number];

const DROPPED_INTEGRATIONS = new Set([
  "Replay",
  "Breadcrumbs",
  "Console",
  "HttpContext",
  "CultureContext",
  "BrowserSession",
  "BrowserTracing",
  "ProcessSession",
  "Http",
]);

const withoutQuery = (url: string) => url.split(/[?#]/, 1)[0];

function pathOf(url: string): string {
  try {
    return new URL(url, "http://localhost").pathname;
  } catch {
    return "";
  }
}

/**
 * Stack strings start with the message, so a message line such as "at Acme (2021)"
 * parses as a frame. Keep only script frames whose file is not part of a message.
 */
function cleanFrames(frames: Frame[], messages: string[]) {
  return frames.flatMap(({ filename, function: fn, lineno, colno }) => {
    if (!filename || lineno === undefined) return [];
    const file = withoutQuery(filename);
    const script = /\.[cm]?[jt]sx?$/.test(file) || file.startsWith("node:");
    // Compare the base name: the SDK rewrites asset URLs before beforeSend runs.
    const name = file.slice(file.lastIndexOf("/") + 1);
    if (!script || messages.some((message) => message.includes(name)))
      return [];
    return [{ filename: file, function: fn, lineno, colno }];
  });
}

function cleanException(value: Exception, messages: string[]) {
  // The message is never sent: exceptions embed raw input (resume text, emails, tokens).
  const type = /^[A-Za-z_$][\w$]{0,99}$/.test(value.type ?? "")
    ? value.type
    : "Error";
  const frames = cleanFrames(value.stacktrace?.frames ?? [], messages);
  return frames.length ? { type, stacktrace: { frames } } : { type };
}

/**
 * Sentry beforeSend: rebuild the event from an allow-list. Cookies, headers, bodies,
 * query strings, user and breadcrumbs never survive because nothing is copied except
 * the fields named here.
 */
export function scrubEvent(event: ErrorEvent, hint: EventHint): ErrorEvent {
  const values = event.exception?.values ?? [];
  const original = hint.originalException;
  // The SDK may truncate `value`, so compare frames against the full message too.
  const messages = [
    ...values.map((v) => v.value ?? ""),
    original instanceof Error ? original.message : String(original ?? ""),
  ];
  const out: ErrorEvent = { type: undefined };
  for (const key of [
    "event_id",
    "timestamp",
    "platform",
    "level",
    "environment",
    "release",
    "sdk",
  ] as const) {
    if (event[key] !== undefined) Object.assign(out, { [key]: event[key] });
  }
  if (event.transaction)
    out.transaction = withoutQuery(event.transaction).slice(0, 200);
  if (values.length)
    out.exception = { values: values.map((v) => cleanException(v, messages)) };
  if (event.request?.url) {
    out.request = {
      url: pathOf(event.request.url),
      method: event.request.method?.slice(0, 10),
    };
  }
  return out;
}

export function initOptions() {
  const environment = process.env.SENTRY_ENVIRONMENT;
  return {
    dsn: process.env.NEXT_PUBLIC_SENTRY_DSN,
    // An explicit `undefined` would override the SDK's own environment fallback.
    ...(environment ? { environment } : {}),
    dataCollection: {
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
      graphQL: { document: false, variables: false },
      genAI: { inputs: false, outputs: false },
      mcp: { inputs: false, outputs: false },
      databaseQueryData: false,
      queues: false,
      stackFrameVariables: false,
      frameContextLines: 0,
    },
    integrations: <T extends { name: string }>(defaults: T[]) =>
      defaults.filter(
        (integration) => !DROPPED_INTEGRATIONS.has(integration.name),
      ),
    beforeBreadcrumb: () => null,
    beforeSend: scrubEvent,
    // No tracesSampleRate: even 0 lets an incoming sampled trace header turn tracing on.
    beforeSendTransaction: () => null,
    // The default "stream" lifecycle ignores beforeSendTransaction.
    traceLifecycle: "static" as const,
    sendClientReports: false,
    enableLogs: false,
    enableMetrics: false,
  } satisfies Record<string, unknown>;
}
