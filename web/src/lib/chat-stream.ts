// One chat turn over POST server-sent events. The generated `chatApiChatPost` is not
// used: it retries refusals without limit and drops the error body. Nothing here is
// logged, because every payload is private.
import { createParser, type EventSourceMessage } from "eventsource-parser";
import type {
  ChatRequest,
  DonePayload,
  ErrorPayload,
  JobResult,
  ToolStatusPayload,
} from "./api/types.gen";
import {
  zDonePayload,
  zErrorPayload,
  zJobsPayload,
  zTokenPayload,
  zToolStatusPayload,
} from "./api/zod.gen";
import { clearGuestSession, guestSession } from "./session";

/** A refusal before the stream started, so the request ran nothing. */
export type ChatHttpError = {
  status: number;
  code: string;
  retryAfter?: number;
};

/**
 * "dropped" means it is unknown whether the turn ran, so only the same turn_key is safe
 * to send again. "done" and "error" are the server's terminal events.
 */
export type ChatOutcome = "done" | "error" | "refused" | "dropped" | "aborted";

export type ChatStreamOptions = {
  signal: AbortSignal;
  onToken: (text: string) => void;
  onToolStatus: (status: ToolStatusPayload) => void;
  /**
   * `closed` lists the IDs that were shown earlier and are no longer open, `compared`
   * those to show side by side.
   */
  onJobs: (jobs: JobResult[], closed: number[], compared: number[]) => void;
  onDone: (done: DonePayload) => void;
  onError: (error: ErrorPayload) => void;
  onHttpError: (error: ChatHttpError) => void;
  onInvalid?: () => void;
  /** A renewed session belongs to someone else, and this message is sent as theirs. */
  onOwnerChanged?: (userId: string) => void;
};

const active = new Set<AbortController>();

export function abortAllChats() {
  for (const controller of active) controller.abort();
}

if (typeof window !== "undefined") {
  window.addEventListener("rk:private-data-cleared", abortAllChats);
}

export async function streamChat(
  req: ChatRequest,
  options: ChatStreamOptions,
): Promise<ChatOutcome> {
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (options.signal.aborted) abort();
  options.signal.addEventListener("abort", abort);
  active.add(controller);
  try {
    return await send(req, controller.signal, options);
  } catch {
    return controller.signal.aborted ? "aborted" : "dropped";
  } finally {
    active.delete(controller);
    options.signal.removeEventListener("abort", abort);
  }
}

async function send(
  req: ChatRequest,
  signal: AbortSignal,
  options: ChatStreamOptions,
): Promise<ChatOutcome> {
  const body = JSON.stringify(req);
  const post = (csrf: string) => {
    signal.throwIfAborted();
    return fetch("/api/chat", {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        "X-CSRF-Token": csrf,
      },
      body,
      signal,
    });
  };

  const session = await guestSession();
  let response = await post(session.csrf_token);
  if (response.status === 401 || response.status === 403) {
    // Refused before anything ran, so this one resend cannot run the turn twice.
    clearGuestSession();
    const renewed = await guestSession();
    signal.throwIfAborted();
    if (renewed.user.id !== session.user.id) {
      if (req.conversation_id) {
        // The conversation and what is on screen belong to the previous owner.
        options.onHttpError({
          status: response.status,
          code: "session_changed",
        });
        return "refused";
      }
      options.onOwnerChanged?.(renewed.user.id);
    }
    response = await post(renewed.csrf_token);
  }
  // A 5xx can come from a proxy after the turn started.
  if (response.status >= 500 || !response.body) return "dropped";
  if (!response.ok) {
    const error = await refusal(response);
    signal.throwIfAborted();
    options.onHttpError(error);
    return "refused";
  }
  return read(response.body, signal, options);
}

async function refusal(response: Response): Promise<ChatHttpError> {
  const parsed = (await response.json().catch(() => null)) as {
    error?: { code?: unknown };
  } | null;
  const code = parsed?.error?.code;
  const retryAfter = Number(response.headers.get("Retry-After") ?? NaN);
  return {
    status: response.status,
    code: typeof code === "string" ? code : "unknown",
    retryAfter: Number.isFinite(retryAfter) ? retryAfter : undefined,
  };
}

async function read(
  stream: ReadableStream<Uint8Array>,
  signal: AbortSignal,
  options: ChatStreamOptions,
): Promise<ChatOutcome> {
  let ended: "done" | "error" | undefined;
  const parser = createParser({
    onEvent(message) {
      // Frames already buffered must not reach a stopped or finished turn.
      if (signal.aborted || ended) return;
      ended = dispatch(message, options);
    },
  });
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  const cancel = () => void reader.cancel().catch(() => undefined);
  signal.addEventListener("abort", cancel);
  try {
    while (!ended && !signal.aborted) {
      const { done, value } = await reader.read();
      if (done) break;
      parser.feed(decoder.decode(value, { stream: true }));
    }
  } finally {
    signal.removeEventListener("abort", cancel);
    cancel();
  }
  return ended ?? (signal.aborted ? "aborted" : "dropped");
}

function dispatch(
  { event, data }: EventSourceMessage,
  options: ChatStreamOptions,
): "done" | "error" | undefined {
  let json: unknown;
  try {
    json = JSON.parse(data);
  } catch {
    options.onInvalid?.();
    return;
  }
  switch (event) {
    case "token": {
      const parsed = zTokenPayload.safeParse(json);
      if (parsed.success) return void options.onToken(parsed.data.text);
      break;
    }
    case "tool_status": {
      const parsed = zToolStatusPayload.safeParse(json);
      if (parsed.success) return void options.onToolStatus(parsed.data);
      break;
    }
    case "jobs": {
      const parsed = zJobsPayload.safeParse(json);
      if (parsed.success)
        return void options.onJobs(
          parsed.data.items as JobResult[],
          parsed.data.closed_job_ids ?? [],
          parsed.data.compared_job_ids ?? [],
        );
      break;
    }
    case "done": {
      const parsed = zDonePayload.safeParse(json);
      if (!parsed.success) break;
      options.onDone(parsed.data);
      return "done";
    }
    case "error": {
      const parsed = zErrorPayload.safeParse(json);
      if (!parsed.success) break;
      options.onError(parsed.data);
      return "error";
    }
  }
  options.onInvalid?.();
}

export type Segment =
  { type: "text"; text: string } | { type: "link"; jobId: number };

const MARKER = /(\[\[job:\d{1,9}\]\])/;
// Any beginning of a marker at the end of the text.
const PARTIAL = /\[(?:\[(?:j(?:o(?:b(?::(?:\d{0,9}\]?)?)?)?)?)?)?$/;

/**
 * Split reply text into text and job links. An ID without a card is never a link. In an
 * `unfinished` reply its card may not have arrived yet, so no part of a marker is shown.
 */
export function resolveMarkers(
  text: string,
  cardIds: ReadonlySet<number>,
  unfinished = false,
): Segment[] {
  const source = unfinished ? text.replace(PARTIAL, "") : text;
  return source.split(MARKER).flatMap<Segment>((part, index) => {
    if (!part) return [];
    if (index % 2 === 0) return [{ type: "text", text: part }];
    const jobId = Number(part.slice("[[job:".length, -2));
    if (cardIds.has(jobId)) return [{ type: "link", jobId }];
    return [{ type: "text", text: unfinished ? "…" : part }];
  });
}
