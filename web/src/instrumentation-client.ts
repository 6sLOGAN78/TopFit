import * as Sentry from "@sentry/nextjs";
import { config } from "zod";

import { initOptions } from "@/lib/monitoring";

export { initOptions, scrubEvent } from "@/lib/monitoring";

// Zod otherwise probes for eval, which the CSP blocks and reports on every page. Next runs
// this file before any page code, and schemas read the setting when they are created.
config({ jitless: true });

/** Inert unless NEXT_PUBLIC_SENTRY_DSN was set at build time. */
export function initClientSentry(): boolean {
  if (!process.env.NEXT_PUBLIC_SENTRY_DSN) return false;
  // Same origin, so the CSP stays connect-src 'self' (app/monitoring/route.ts).
  Sentry.init({ ...initOptions(), tunnel: "/monitoring" });
  return true;
}

initClientSentry();
