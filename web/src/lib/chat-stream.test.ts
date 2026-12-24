// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { abortAllChats, resolveMarkers, streamChat } from "./chat-stream";

const session = vi.hoisted(() => ({
  guestSession: vi.fn(),
  clearGuestSession: vi.fn(),
}));
vi.mock("./session", () => session);

const fetchMock = vi.fn();
const guest = (id = "g1", token = "t1") => ({
  user: { id },
  csrf_token: token,
});
const request = { message: "python jobs", turn_key: "k1" };

beforeEach(() => {
  session.guestSession.mockResolvedValue(guest());
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

function sse(event: string, data: unknown) {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}
const done = sse("done", {
  conversation_id: "0f8fad5b-d9cb-469f-a165-70867728950e",
  message_id: 2,
  degraded: false,
});
const bytes = (s: string) => new TextEncoder().encode(s);

function respond(chunks: (string | Uint8Array)[], end = true) {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const c of chunks)
        controller.enqueue(typeof c === "string" ? bytes(c) : c);
      if (end) controller.close();
    },
  });
  return new Response(body, {
    status: 200,
    headers: { "content-type": "text/event-stream" },
  });
}

function handlers() {
  return {
    onToken: vi.fn(),
    onToolStatus: vi.fn(),
    onJobs: vi.fn(),
    onDone: vi.fn(),
    onError: vi.fn(),
    onHttpError: vi.fn(),
    onInvalid: vi.fn(),
  };
}
const run = (h: ReturnType<typeof handlers>, signal?: AbortSignal) =>
  streamChat(request, {
    signal: signal ?? new AbortController().signal,
    ...h,
  });

describe("streamChat", () => {
  it("posts the request with cookies and the CSRF header", async () => {
    fetchMock.mockResolvedValue(respond([done]));
    const h = handlers();
    expect(await run(h)).toBe("done");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/chat");
    expect(init.method).toBe("POST");
    expect(init.credentials).toBe("include");
    expect(new Headers(init.headers).get("x-csrf-token")).toBe("t1");
    expect(JSON.parse(init.body)).toEqual(request);
  });

  it("decodes a rupee sign split across two reads", async () => {
    const frame = bytes(sse("token", { text: "₹10 LPA" }));
    const cut = frame.indexOf(0xe2) + 2; // after 0xe2 0x82, before 0xb9
    expect([frame[cut - 2], frame[cut - 1], frame[cut]]).toEqual([
      0xe2, 0x82, 0xb9,
    ]);
    fetchMock.mockResolvedValue(
      respond([frame.slice(0, cut), frame.slice(cut), done]),
    );
    const h = handlers();
    await run(h);
    expect(h.onToken).toHaveBeenCalledExactlyOnceWith("₹10 LPA");
  });

  it("joins a CRLF frame split across three reads and ignores pings", async () => {
    const frame = 'event: jobs\r\ndata: {"items": []}\r\n\r\n';
    fetchMock.mockResolvedValue(
      respond([
        ": ping\r\n\r\n",
        frame.slice(0, 11),
        frame.slice(11, frame.length - 3),
        frame.slice(frame.length - 3),
        done,
      ]),
    );
    const h = handlers();
    expect(await run(h)).toBe("done");
    expect(h.onJobs).toHaveBeenCalledExactlyOnceWith([], [], []);
    expect(h.onInvalid).not.toHaveBeenCalled();
  });

  it("drops invalid frames", async () => {
    fetchMock.mockResolvedValue(
      respond([sse("token", { txt: "no" }), "event: token\ndata: {\n\n", done]),
    );
    const h = handlers();
    expect(await run(h)).toBe("done");
    expect(h.onToken).not.toHaveBeenCalled();
    expect(h.onInvalid).toHaveBeenCalledTimes(2);
  });

  it("delivers nothing after the terminal event", async () => {
    fetchMock.mockResolvedValue(
      respond([done + sse("token", { text: "late" })]),
    );
    const h = handlers();
    await run(h);
    expect(h.onToken).not.toHaveBeenCalled();
  });

  it("reports a server error event", async () => {
    fetchMock.mockResolvedValue(
      respond([sse("error", { code: "llm_unavailable", message: "no" })]),
    );
    const h = handlers();
    expect(await run(h)).toBe("error");
    expect(h.onError).toHaveBeenCalledWith({
      code: "llm_unavailable",
      message: "no",
    });
  });

  it("reports a stream without a terminal event, a network failure and a 5xx as dropped", async () => {
    fetchMock.mockResolvedValueOnce(respond([sse("token", { text: "Hi" })]));
    expect(await run(handlers())).toBe("dropped");
    fetchMock.mockRejectedValueOnce(new TypeError("offline"));
    expect(await run(handlers())).toBe("dropped");
    fetchMock.mockResolvedValueOnce(new Response("bad", { status: 502 }));
    expect(await run(handlers())).toBe("dropped");
    session.guestSession.mockRejectedValueOnce(new Error("no session"));
    expect(await run(handlers())).toBe("dropped");
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("does not deliver buffered frames after an abort", async () => {
    for (const stop of ["signal", "all", "event"]) {
      fetchMock.mockResolvedValue(
        respond(
          [sse("token", { text: "a" }) + sse("token", { text: "b" }) + done],
          false,
        ),
      );
      const controller = new AbortController();
      const h = handlers();
      h.onToken.mockImplementation(() => {
        if (stop === "signal") controller.abort();
        else if (stop === "all") abortAllChats();
        else window.dispatchEvent(new Event("rk:private-data-cleared"));
      });
      expect(await run(h, controller.signal)).toBe("aborted");
      expect(h.onToken).toHaveBeenCalledTimes(1);
      expect(h.onDone).not.toHaveBeenCalled();
    }
  });

  it("aborts while waiting for more bytes", async () => {
    fetchMock.mockResolvedValue(respond([], false));
    const controller = new AbortController();
    const outcome = run(handlers(), controller.signal);
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled());
    controller.abort();
    expect(await outcome).toBe("aborted");
  });

  it.each([
    [429, "rate_limited", { "Retry-After": "86400" }, 86400],
    [409, "conversation_full", {}, undefined],
    [404, "not_found", {}, undefined],
    [422, "validation_error", {}, undefined],
  ])("reports a %i refusal", async (status, code, headers, retryAfter) => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ error: { code, message: "no" } }), {
        status,
        headers,
      }),
    );
    const h = handlers();
    expect(await run(h)).toBe("refused");
    expect(h.onHttpError).toHaveBeenCalledWith({ status, code, retryAfter });
  });

  it("renews the session after a 403 and resends once with the same key", async () => {
    session.guestSession
      .mockResolvedValueOnce(guest())
      .mockResolvedValue(guest("g1", "t2"));
    fetchMock
      .mockResolvedValueOnce(new Response("{}", { status: 403 }))
      .mockResolvedValueOnce(respond([done]));
    expect(await run(handlers())).toBe("done");
    expect(session.clearGuestSession).toHaveBeenCalledOnce();
    const sent = fetchMock.mock.calls.map(([, init]) => init);
    expect(sent[1].body).toBe(sent[0].body);
    expect(new Headers(sent[1].headers).get("x-csrf-token")).toBe("t2");
  });

  it("stops after a second 403", async () => {
    fetchMock.mockImplementation(
      async () => new Response("{}", { status: 403 }),
    );
    const h = handlers();
    expect(await run(h)).toBe("refused");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(h.onHttpError.mock.calls[0][0].status).toBe(403);
  });

  it("resends a new chat under a renewed owner and says so", async () => {
    session.guestSession
      .mockResolvedValueOnce(guest())
      .mockResolvedValue(guest("g2"));
    fetchMock
      .mockResolvedValueOnce(new Response("{}", { status: 401 }))
      .mockResolvedValueOnce(respond([done]));
    const onOwnerChanged = vi.fn();
    const outcome = await streamChat(request, {
      signal: new AbortController().signal,
      ...handlers(),
      onOwnerChanged,
    });
    expect(outcome).toBe("done");
    expect(onOwnerChanged).toHaveBeenCalledExactlyOnceWith("g2");
  });

  it("does not resend an old conversation under a new owner", async () => {
    session.guestSession
      .mockResolvedValueOnce(guest())
      .mockResolvedValue(guest("g2"));
    fetchMock.mockResolvedValue(new Response("{}", { status: 403 }));
    const h = handlers();
    await streamChat(
      { ...request, conversation_id: "c1" },
      { signal: new AbortController().signal, ...h },
    );
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(h.onHttpError.mock.calls[0][0].code).toBe("session_changed");
  });
});

describe("resolveMarkers", () => {
  it("links known IDs and keeps unknown ones as text", () => {
    expect(resolveMarkers("See [[job:7]] and [[job:9]]", new Set([7]))).toEqual(
      [
        { type: "text", text: "See " },
        { type: "link", jobId: 7 },
        { type: "text", text: " and " },
        { type: "text", text: "[[job:9]]" },
      ],
    );
  });

  it("never shows part of a marker in an unfinished reply", () => {
    const full = "Try [[job:12]] now";
    for (let end = 0; end <= full.length; end++) {
      const shown = resolveMarkers(full.slice(0, end), new Set(), true)
        .map((s) => (s.type === "text" ? s.text : ""))
        .join("");
      expect(shown).not.toContain("[");
    }
    expect(resolveMarkers("A [[job:12]] b", new Set(), true)).toEqual([
      { type: "text", text: "A " },
      { type: "text", text: "…" },
      { type: "text", text: " b" },
    ]);
  });
});
