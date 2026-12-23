import * as Sentry from "@sentry/nextjs";

import { initOptions } from "@/lib/monitoring";
import { hideErrorMessages } from "@/lib/server-log";

/** Runs once per Node or edge server. Sentry stays inert without a DSN. */
export function register() {
  // In development the full message is useful and stays on this machine.
  if (process.env.NODE_ENV === "production") hideErrorMessages(console);
  if (!process.env.NEXT_PUBLIC_SENTRY_DSN) return;
  Sentry.init(initOptions());
}

// Server render and route handler errors; a no-op when Sentry was not initialised.
export const onRequestError = Sentry.captureRequestError;
