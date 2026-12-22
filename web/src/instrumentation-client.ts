import * as Sentry from "@sentry/nextjs";

import { initOptions } from "@/lib/monitoring";

export { initOptions, scrubEvent } from "@/lib/monitoring";

/** Inert unless NEXT_PUBLIC_SENTRY_DSN was set at build time. */
export function initClientSentry(): boolean {
  if (!process.env.NEXT_PUBLIC_SENTRY_DSN) return false;
  // Same origin, so the CSP stays connect-src 'self' (app/monitoring/route.ts).
  Sentry.init({ ...initOptions(), tunnel: "/monitoring" });
  return true;
}

initClientSentry();
