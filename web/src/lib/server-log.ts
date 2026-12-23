// Next prints unhandled errors to the container log with their full message, and a message
// can hold private text. Sentry has its own scrubber (monitoring.ts); this one covers stdout.

const FRAME = /^\s+at (?:[\w$.<>[\] ]+ \()?[^()\n]+\.[cm]?[jt]sx?:\d+:\d+\)?$/;

/** The error's type, digest and script locations, without its message or cause. */
export function describeError(error: Error): string {
  const name = /^[A-Za-z_$][\w$]{0,99}$/.test(error.name)
    ? error.name
    : "Error";
  const digest = (error as { digest?: unknown }).digest;
  const known = typeof digest === "string" && /^[\w@]{1,40}$/.test(digest);
  // The stack repeats the message, so drop every line that is also part of it.
  const message = new Set(error.message.split("\n"));
  const frames = (error.stack ?? "")
    .split("\n")
    .filter((line) => FRAME.test(line) && !message.has(line));
  return [known ? `${name} (digest ${digest})` : name, ...frames].join("\n");
}

/** Make `console.error` and `console.warn` print errors without their messages. */
export function hideErrorMessages(target: Pick<Console, "error" | "warn">) {
  for (const level of ["error", "warn"] as const) {
    const write = target[level].bind(target);
    target[level] = (...args: unknown[]) =>
      write(
        ...args.map((arg) => (arg instanceof Error ? describeError(arg) : arg)),
      );
  }
}
