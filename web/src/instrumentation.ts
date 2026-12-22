import * as Sentry from "@sentry/nextjs";

import { initOptions } from "@/lib/monitoring";

/** Runs once per Node or edge server; inert without a DSN. */
export function register() {
  if (!process.env.NEXT_PUBLIC_SENTRY_DSN) return;
  Sentry.init(initOptions());
}

// Server render and route handler errors; a no-op when Sentry was not initialised.
export const onRequestError = Sentry.captureRequestError;
