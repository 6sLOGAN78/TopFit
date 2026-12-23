import { useMemo, type MouseEvent } from "react";
import {
  createImpressionsApiInteractionsImpressionsPost,
  createInteractionApiInteractionsPost,
} from "./api";
import { trackingClient } from "./session";

const VISIBLE_MS = 1000;
const SEND_AFTER_MS = 5000;
const BATCH = 10;

/** Nobody waits for tracking: a failed request is dropped, and the user never hears of it. */
const quietly = (request: Promise<unknown>) =>
  void request.catch(() => undefined);
// sendBeacon cannot send the CSRF header, so keepalive lets a request outlive the page.
const TRACKING = { client: trackingClient, keepalive: true };

export function sendImpressions(searchLogId: string, jobIds: number[]) {
  quietly(
    createImpressionsApiInteractionsImpressionsPost({
      ...TRACKING,
      body: { search_log_id: searchLogId, job_ids: jobIds },
    }),
  );
}

/**
 * Link props that record an open. The server knows the position. A middle click is an
 * auxclick; Enter on a link is a click.
 */
export function onOpened(
  jobId: number,
  searchLogId: string | null | undefined,
  action: "click" | "apply_click",
): {
  onClick?: (event: MouseEvent) => void;
  onAuxClick?: (event: MouseEvent) => void;
} {
  if (!searchLogId) return {};
  const send = () =>
    quietly(
      createInteractionApiInteractionsPost({
        ...TRACKING,
        body: { job_id: jobId, action, search_log_id: searchLogId },
      }),
    );
  return {
    onClick: send,
    onAuxClick: (event) => {
      if (event.button === 1) send();
    },
  };
}

export type ImpressionTracker = {
  /** Watch a job's card. Returns a function that stops; the last one sends what is left. */
  observe: (card: Element, jobId: number) => () => void;
};

/**
 * Collect the jobs of one search that were seen: half of the card, for one second. A job
 * counts once, and a batch is sent once.
 */
export function createImpressionTracker(
  searchLogId: string,
  {
    send = sendImpressions,
    Observer = globalThis.IntersectionObserver as
      typeof IntersectionObserver | undefined,
    clock = globalThis as Pick<
      typeof globalThis,
      "setTimeout" | "clearTimeout"
    >,
  } = {},
): ImpressionTracker {
  type Timer = ReturnType<typeof setTimeout>;
  const cards = new Map<Element, number>();
  const inView = new Set<Element>();
  const waiting = new Map<Element, Timer>();
  const seen = new Set<number>();
  let queue: number[] = [];
  let due: Timer | undefined;
  let observer: IntersectionObserver | undefined;

  function flush() {
    clock.clearTimeout(due);
    due = undefined;
    if (queue.length) send(searchLogId, queue);
    queue = [];
  }

  function count(card: Element) {
    waiting.delete(card);
    const jobId = cards.get(card)!;
    seen.add(jobId);
    queue.push(jobId);
    if (queue.length >= BATCH) flush();
    else due ??= clock.setTimeout(flush, SEND_AFTER_MS);
  }

  function start(card: Element) {
    if (
      document.visibilityState === "hidden" ||
      waiting.has(card) ||
      seen.has(cards.get(card)!)
    )
      return;
    waiting.set(
      card,
      clock.setTimeout(() => count(card), VISIBLE_MS),
    );
  }

  function cancel(card: Element) {
    clock.clearTimeout(waiting.get(card));
    waiting.delete(card);
  }

  function onIntersect(entries: IntersectionObserverEntry[]) {
    for (const { target, intersectionRatio } of entries) {
      if (!cards.has(target)) continue;
      if (intersectionRatio >= 0.5) {
        inView.add(target);
        start(target);
      } else {
        inView.delete(target);
        cancel(target);
      }
    }
  }

  // The observer reports nothing when the tab changes, because the cards do not move.
  function onVisibility() {
    if (document.visibilityState === "hidden") {
      inView.forEach(cancel);
      flush();
    } else inView.forEach(start);
  }

  return {
    observe(card, jobId) {
      if (!Observer) return () => undefined;
      if (!observer) {
        observer = new Observer(onIntersect, { threshold: 0.5 });
        document.addEventListener("visibilitychange", onVisibility);
      }
      cards.set(card, jobId);
      observer.observe(card);
      return () => {
        observer?.unobserve(card);
        cancel(card);
        inView.delete(card);
        cards.delete(card);
        if (cards.size) return;
        flush();
        observer?.disconnect();
        observer = undefined;
        document.removeEventListener("visibilitychange", onVisibility);
      };
    },
  };
}

/** One tracker per search. Without a search there is nothing to count. */
export function useImpressions(
  searchLogId: string | null | undefined,
): ImpressionTracker | null {
  return useMemo(
    () => (searchLogId ? createImpressionTracker(searchLogId) : null),
    [searchLogId],
  );
}
