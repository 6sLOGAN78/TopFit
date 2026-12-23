// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  createImpressionTracker,
  onOpened,
  sendImpressions,
} from "./impressions";
import { onGuestExpiry, trackingClient } from "./session";

const LOG = "2f8fad5b-d9cb-469f-a165-70867728950e";

let visibility: "visible" | "hidden";
function setVisibility(value: typeof visibility) {
  visibility = value;
  document.dispatchEvent(new Event("visibilitychange"));
}

class FakeObserver {
  static all: FakeObserver[] = [];
  targets = new Set<Element>();
  constructor(
    private callback: (entries: IntersectionObserverEntry[]) => void,
    public options: IntersectionObserverInit,
  ) {
    FakeObserver.all.push(this);
  }
  observe(el: Element) {
    this.targets.add(el);
  }
  unobserve(el: Element) {
    this.targets.delete(el);
  }
  disconnect() {
    this.targets.clear();
  }
  show(el: Element, intersectionRatio: number) {
    this.callback([
      { target: el, intersectionRatio } as unknown as IntersectionObserverEntry,
    ]);
  }
}

beforeEach(() => {
  vi.useFakeTimers();
  visibility = "visible";
  vi.spyOn(document, "visibilityState", "get").mockImplementation(
    () => visibility,
  );
  FakeObserver.all = [];
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function setup() {
  const send = vi.fn();
  const tracker = createImpressionTracker(LOG, {
    send,
    Observer: FakeObserver as unknown as typeof IntersectionObserver,
  });
  const cards = new Map<number, Element>();
  const stops = new Map<number, () => void>();
  const add = (id: number) => {
    const el = document.createElement("article");
    cards.set(id, el);
    stops.set(id, tracker.observe(el, id));
  };
  const show = (id: number, ratio = 0.5) =>
    FakeObserver.all.at(-1)!.show(cards.get(id)!, ratio);
  const sent = () => send.mock.calls.map(([log, ids]) => [log, [...ids]]);
  return { add, show, sent, stop: (id: number) => stops.get(id)!() };
}

describe("tracker", () => {
  it("counts half a card after one second, once", () => {
    const t = setup();
    [1, 2, 3].forEach(t.add);
    expect(FakeObserver.all[0].options).toEqual({ threshold: 0.5 });
    t.show(1);
    t.show(2);
    t.show(3, 0.49);
    vi.advanceTimersByTime(500);
    t.show(2, 0.2);
    vi.advanceTimersByTime(499);
    t.show(1, 0.9); // still in view, so the second is not started again
    vi.advanceTimersByTime(1);
    t.show(1, 0);
    t.show(1);
    vi.advanceTimersByTime(60_000);
    expect(t.sent()).toEqual([[LOG, [1]]]);
  });

  it("sends at ten jobs, or five seconds after the first", () => {
    const t = setup();
    const ids = Array.from({ length: 23 }, (_, i) => i + 1);
    ids.forEach(t.add);
    ids.forEach((id) => t.show(id));
    vi.advanceTimersByTime(1000);
    expect(t.sent()).toEqual([
      [LOG, ids.slice(0, 10)],
      [LOG, ids.slice(10, 20)],
    ]);
    vi.advanceTimersByTime(4999);
    expect(t.sent()).toHaveLength(2);
    vi.advanceTimersByTime(1);
    expect(t.sent()[2]).toEqual([LOG, [21, 22, 23]]);
    vi.advanceTimersByTime(60_000);
    expect(t.sent()).toHaveLength(3);
  });

  it("sends when the page is hidden, and does not count time spent hidden", () => {
    const t = setup();
    [1, 2].forEach(t.add);
    t.show(1);
    vi.advanceTimersByTime(1000);
    t.show(2);
    vi.advanceTimersByTime(900);
    setVisibility("hidden");
    expect(t.sent()).toEqual([[LOG, [1]]]);
    vi.advanceTimersByTime(60_000);
    expect(t.sent()).toHaveLength(1);
    setVisibility("visible");
    vi.advanceTimersByTime(999);
    setVisibility("hidden");
    expect(t.sent()).toHaveLength(1);
    setVisibility("visible");
    vi.advanceTimersByTime(1000);
    setVisibility("hidden");
    expect(t.sent()).toEqual([
      [LOG, [1]],
      [LOG, [2]],
    ]);
  });

  it("sends what is left when the list goes away, and can start again", () => {
    const t = setup();
    [1, 2].forEach(t.add);
    t.show(1);
    vi.advanceTimersByTime(1000);
    t.show(2);
    t.stop(1);
    expect(t.sent()).toEqual([]);
    t.stop(2);
    expect(t.sent()).toEqual([[LOG, [1]]]);
    vi.advanceTimersByTime(60_000);
    expect(t.sent()).toHaveLength(1);
    // React mounts twice in development.
    [1, 2].forEach(t.add);
    expect(FakeObserver.all).toHaveLength(2);
    [1, 2].forEach((id) => t.show(id));
    vi.advanceTimersByTime(6000);
    expect(t.sent()[1]).toEqual([LOG, [2]]);
  });

  it("does nothing without IntersectionObserver", () => {
    expect(globalThis.IntersectionObserver).toBeUndefined();
    const send = vi.fn();
    const tracker = createImpressionTracker(LOG, { send });
    const stop = tracker.observe(document.createElement("article"), 1);
    vi.advanceTimersByTime(60_000);
    setVisibility("hidden");
    stop();
    expect(send).not.toHaveBeenCalled();
  });
});

describe("requests", () => {
  const TOKEN = "csrf";
  let requests: Request[];
  let answer: () => Promise<Response>;
  const tracked = () => requests.filter((r) => !r.url.endsWith("/auth/guest"));

  beforeEach(() => {
    vi.useRealTimers();
    requests = [];
    answer = async () => new Response(null, { status: 204 });
    trackingClient.setConfig({ baseUrl: window.location.origin });
    vi.stubGlobal("fetch", async (request: Request) => {
      requests.push(request);
      if (!request.url.endsWith("/auth/guest")) return answer();
      return Response.json({
        user: { id: LOG, is_guest: true },
        csrf_token: TOKEN,
      });
    });
    // The guest bootstrap goes through the default client, with a relative address.
    const Base = globalThis.Request;
    vi.stubGlobal(
      "Request",
      class extends Base {
        constructor(url: string, init?: RequestInit) {
          super(new URL(url, window.location.origin), init);
        }
      },
    );
  });
  const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

  it("carries the CSRF header and outlives the page", async () => {
    sendImpressions(LOG, [1, 2]);
    await vi.waitFor(() => expect(tracked()).toHaveLength(1));
    const [request] = tracked();
    expect(new URL(request.url).pathname).toBe("/api/interactions/impressions");
    expect(request.headers.get("X-CSRF-Token")).toBe(TOKEN);
    expect(request.keepalive).toBe(true);
    expect(await request.json()).toEqual({
      search_log_id: LOG,
      job_ids: [1, 2],
    });
  });

  it("records an open for a left, middle or keyboard click, never a right click", async () => {
    const props = onOpened(7, LOG, "apply_click");
    const event = (button: number) => ({ button }) as React.MouseEvent;
    props.onClick!(event(0));
    props.onAuxClick!(event(1));
    props.onAuxClick!(event(2));
    await settle();
    expect(tracked()).toHaveLength(2);
    for (const request of tracked()) {
      expect(new URL(request.url).pathname).toBe("/api/interactions");
      expect(request.headers.get("X-CSRF-Token")).toBe(TOKEN);
      expect(request.keepalive).toBe(true);
      expect(await request.json()).toEqual({
        job_id: 7,
        action: "apply_click",
        search_log_id: LOG,
      });
    }
    expect(onOpened(7, null, "click")).toEqual({});
  });

  it.each([429, 404, 403, 401, 500, 0])(
    "drops a batch after %i without a retry, an error or a new session",
    async (status) => {
      const expired = vi.fn();
      const unhandled = vi.fn();
      const logged = vi.spyOn(console, "error");
      const off = onGuestExpiry(expired);
      process.on("unhandledRejection", unhandled);
      answer = async () => {
        if (!status) throw new TypeError("network");
        return Response.json({ error: {} }, { status });
      };
      sendImpressions(LOG, [1]);
      onOpened(1, LOG, "click").onClick!({ button: 0 } as React.MouseEvent);
      await settle();
      expect(tracked()).toHaveLength(2);
      for (const spy of [expired, unhandled, logged])
        expect(spy).not.toHaveBeenCalled();
      process.off("unhandledRejection", unhandled);
      off();
    },
  );
});
