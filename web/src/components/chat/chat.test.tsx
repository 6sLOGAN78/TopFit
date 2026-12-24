// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Chat from "@/app/chat/page";
import { SiteHeader } from "@/components/search/site-header";

const api = vi.hoisted(() => ({
  list: vi.fn(),
  detail: vi.fn(),
  post: vi.fn(),
}));
const session = vi.hoisted(() => ({ owner: "guest", renewTo: "" }));
vi.mock("@/lib/session", () => ({
  guestSession: async () => ({
    user: { id: session.owner },
    csrf_token: "t",
  }),
  trackingClient: {},
  clearGuestSession: () => {
    if (session.renewTo) session.owner = session.renewTo;
  },
}));
vi.mock("@/lib/api", () => ({
  listConversationsApiConversationsGet: api.list,
  getConversationApiConversationsConversationIdGet: api.detail,
}));
vi.mock("@/lib/api/@tanstack/react-query.gen", () => ({
  createInteractionApiInteractionsPostMutation: () => ({
    mutationFn: api.post,
  }),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/chat",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/components/search/settings-sheet", () => ({
  SettingsSheet: () => null,
}));

const CID = "0f8fad5b-d9cb-469f-a165-70867728950e";
const UNAVAILABLE = "Chat is unavailable right now. You can still search jobs.";
const fetchMock = vi.fn();

beforeEach(() => {
  api.list.mockResolvedValue({ data: [] });
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  Object.assign(session, { owner: "guest", renewTo: "" });
  cleanup();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

function job(id: number) {
  return {
    id,
    title: "Engineer " + id,
    company: "Acme",
    skills: [],
    matched_skills: [],
    cities: [],
    city: null,
    country_code: null,
    employment_type: "full_time",
    remote_type: "remote",
    remote_eligibility: "india",
    seniority: "mid",
    salary_min_lpa: null,
    salary_max_lpa: null,
    salary_is_estimate: false,
    ghost_reasons: [],
    why_matched: "",
    onsite_days_per_week: null,
    source: "remotive",
    source_display_name: "Board",
    posted_at: null,
    first_seen_at: "2026-11-01T00:00:00Z",
    last_seen_at: "2026-12-10T00:00:00Z",
    url: "https://example.com",
    score: 1,
  };
}

/** The transcript. A card title is a link with the same name as a reference to it. */
const messages = () => within(screen.getByRole("list", { name: "Messages" }));

/** A chat response the test writes to by hand. */
function live() {
  let out!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      out = c;
    },
  });
  const send = async (event: string, data: unknown) => {
    await act(async () => {
      try {
        out.enqueue(
          new TextEncoder().encode(
            `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`,
          ),
        );
      } catch {
        // The reader cancelled the stream.
      }
      await new Promise((r) => setTimeout(r));
    });
  };
  return {
    response: new Response(body, { status: 200 }),
    send,
    token: (text: string) => send("token", { text }),
    status: (tool: string, state: string) =>
      send("tool_status", { tool, state, label: "server label" }),
    jobs: (...ids: number[]) => send("jobs", { items: ids.map(job) }),
    done: () =>
      send("done", { conversation_id: CID, message_id: 2, degraded: false }),
    error: (code: string, message = "Server message") =>
      send("error", { code, message }),
    end: () =>
      act(async () => {
        out.close();
        await new Promise((r) => setTimeout(r));
      }),
  };
}

/** Queue one streamed response. */
function next() {
  const stream = live();
  fetchMock.mockResolvedValueOnce(stream.response);
  return stream;
}

const sent = (n: number) => JSON.parse(fetchMock.mock.calls[n][1].body);

function show() {
  const user = userEvent.setup();
  const client = new QueryClient();
  const view = render(
    <QueryClientProvider client={client}>
      <Chat />
    </QueryClientProvider>,
  );
  return { user, client, view };
}
type User = ReturnType<typeof userEvent.setup>;
const input = () =>
  screen.getByRole("textbox", {
    name: "What kind of job are you looking for?",
  }) as HTMLTextAreaElement;
async function ask(user: User, text: string, calls: number) {
  await user.type(input(), text + "{Enter}");
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(calls));
}
async function retry(user: User, calls: number) {
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(calls));
}
const transcript = () => screen.getByRole("list", { name: "Messages" });

function detail(content: string, extra: object = {}) {
  return {
    id: CID,
    title: "Backend",
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    messages: [
      { id: 1, role: "user", content: "python jobs", status: "complete" },
      { id: 2, role: "assistant", content, status: "complete" },
    ],
    jobs: [job(7)],
    closed_job_ids: [],
    ...extra,
  };
}
const listed = (id = CID, title = "Backend") => ({
  data: [{ id, title, updated_at: "2026-12-01T00:00:00Z" }],
});

it("resolves markers from conversation detail after reload", async () => {
  api.list.mockResolvedValue(listed());
  api.detail.mockResolvedValue({
    data: detail("Try [[job:7]] not [[job:9]]", { closed_job_ids: [7] }),
  });
  const { user } = show();
  await screen.findByRole("option", { name: "Backend" });
  await user.selectOptions(screen.getByRole("combobox"), CID);

  const link = await messages().findByRole("link", { name: "Engineer 7" });
  expect(transcript().textContent).toContain("not [[job:9]]");
  expect(messages().getAllByRole("link", { name: /Engineer/ })).toHaveLength(1);
  // A closed job keeps its card, without Open, Save or Skip.
  screen.getByText("Closed");
  expect(screen.queryByRole("link", { name: /Open/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  await user.click(link);
  expect(document.activeElement).toBe(
    screen.getByRole("heading", { name: "Engineer 7" }),
  );
});

it("announces status and the complete reply, and focuses the jobs", async () => {
  const stream = next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  await stream.status("search_jobs", "running");
  const [status, announcement] = screen.getAllByRole("status");
  expect(status.textContent).toBe("Searching jobs…");
  await stream.status("search_jobs", "done");
  await stream.token("Look at ");
  await stream.token("[[job:7]]");
  expect(announcement.textContent).toBe("");
  expect(document.activeElement).toBe(input());
  await stream.jobs(7);
  await stream.done();
  await waitFor(() =>
    expect(announcement.textContent).toBe("Look at Engineer 7"),
  );
  expect(status.textContent).toBe("");
  messages().getByRole("link", { name: "Engineer 7" });
  expect(screen.queryByText(/No jobs matched/)).toBeNull();

  await user.click(screen.getByRole("link", { name: "View jobs (1)" }));
  expect(document.activeElement).toBe(
    screen.getByRole("heading", { name: "Jobs from this chat" }),
  );
  api.post.mockResolvedValue({});
  await user.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByText("Job saved.");
  expect(document.activeElement).toBe(
    screen.getByRole("heading", { name: "Engineer 7" }),
  );
  expect(api.post.mock.calls[0][0].body).toEqual({
    action: "save",
    job_id: 7,
    position: 1,
    search_log_id: null,
  });

  // The next message continues this conversation under a new key.
  next();
  await ask(user, "more", 2);
  expect(sent(1).conversation_id).toBe(CID);
  expect(sent(1).turn_key).not.toBe(sent(0).turn_key);
});

it("never shows part of a marker while streaming", async () => {
  const stream = next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  for (const piece of ["See [", "[jo", "b:7", "]", "] now"]) {
    await stream.token(piece);
    expect(transcript().textContent).not.toMatch(/\[|job:/);
  }
  await stream.jobs(7);
  await stream.done();
  messages().getByRole("link", { name: "Engineer 7" });
});

it("says when a search matched nothing", async () => {
  const stream = next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  await stream.status("search_jobs", "running");
  await stream.status("search_jobs", "done");
  await stream.token("Nothing this time.");
  await stream.done();
  screen.getByText(
    "No jobs matched those filters. Try a wider location or lower salary.",
  );
});

it("sends on Enter, not on Shift+Enter or during composition", async () => {
  const { user } = show();
  await user.type(input(), "one{Shift>}{Enter}{/Shift}two");
  expect(input().value).toBe("one\ntwo");
  fireEvent.keyDown(input(), { key: "Enter", isComposing: true });
  fireEvent.keyDown(input(), { key: "Enter", keyCode: 229 });
  expect(fetchMock).not.toHaveBeenCalled();
  next();
  await user.keyboard("{Enter}");
  await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
  expect(sent(0).message).toBe("one\ntwo");
  expect(input().value).toBe("");
});

it("stops on request and retries only on click, with a new key", async () => {
  const first = next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  await first.token("Half a rep");
  await user.click(screen.getByRole("button", { name: "Stop" }));
  screen.getByText("Connection interrupted");
  expect(document.activeElement).toBe(input());
  await first.token("LATE");
  expect(screen.queryByText(/LATE/)).toBeNull();
  expect(fetchMock).toHaveBeenCalledOnce();

  const second = next();
  await retry(user, 2);
  expect(sent(1).turn_key).not.toBe(sent(0).turn_key);
  expect(sent(1).message).toBe("python jobs");
  expect(document.activeElement).toBe(input());
  await second.token("Fresh reply");
  expect(transcript().textContent).toContain("Fresh reply");
  expect(transcript().textContent).not.toContain("Half a rep");
  expect(screen.getAllByText("python jobs")).toHaveLength(1);
});

it("resends the same key after a dropped stream and replaces the text", async () => {
  const first = next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  await first.token("Partial");
  await first.end();
  await screen.findByText("Connection interrupted");
  expect(fetchMock).toHaveBeenCalledOnce();

  // Still being stored: keep the key.
  const busy = next();
  await retry(user, 2);
  await busy.error("rate_limited", "A reply is still being written.");
  await screen.findByText("A reply is still being written.");
  // The replay: one token, no tool_status.
  const replay = next();
  await retry(user, 3);
  await replay.token("Partial and the rest");
  await replay.done();
  expect(sent(1).turn_key).toBe(sent(0).turn_key);
  expect(sent(2).turn_key).toBe(sent(0).turn_key);
  expect(transcript().textContent).toContain("TopFit: Partial and the rest");
  expect(transcript().textContent!.match(/Partial/g)).toHaveLength(1);
});

it("uses a new key once a replay reports an internal error", async () => {
  fetchMock.mockRejectedValueOnce(new TypeError("offline"));
  const { user } = show();
  await ask(user, "python jobs", 1);
  await screen.findByText("Connection interrupted");
  const replay = next();
  await retry(user, 2);
  await replay.error("internal", "That reply was interrupted.");
  await screen.findByText("That reply was interrupted.");
  next();
  await retry(user, 3);
  expect(sent(1).turn_key).toBe(sent(0).turn_key);
  expect(sent(2).turn_key).not.toBe(sent(0).turn_key);
});

it("offers search when chat is unavailable", async () => {
  const stream = next();
  const { user } = show();
  await ask(user, "secret salary wish", 1);
  await stream.error("llm_unavailable");
  await screen.findByText(UNAVAILABLE);
  expect(
    screen.getByRole("link", { name: "Search jobs" }).getAttribute("href"),
  ).toBe("/");
  next();
  await retry(user, 2);
  expect(sent(1).turn_key).not.toBe(sent(0).turn_key);
  expect(window.location.href).not.toContain("secret");
  expect(localStorage.length + sessionStorage.length).toBe(0);
});

it("continues the conversation a failed first turn created", async () => {
  const first = next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  await first.error("llm_unavailable");

  const other = "11111111-1111-4111-8111-111111111111";
  api.list.mockResolvedValue({
    data: [...listed(other).data, ...listed().data],
  });
  api.detail.mockImplementation(async ({ path }) => ({
    data: detail("", {
      messages: [
        {
          role: "user",
          content:
            path.conversation_id === CID ? "python jobs" : "something else",
        },
      ],
    }),
  }));
  next();
  await retry(user, 2);
  expect(sent(1).conversation_id).toBe(CID);
});

it("starts a new conversation when it cannot tell which one failed", async () => {
  next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  await user.click(screen.getByRole("button", { name: "Stop" }));

  const other = "11111111-1111-4111-8111-111111111111";
  api.list.mockResolvedValue({
    data: [...listed(other).data, ...listed().data],
  });
  api.detail.mockResolvedValue({
    data: detail("", {
      messages: [{ role: "user", content: "python jobs" }],
    }),
  });
  next();
  await ask(user, "remote only", 2);
  expect(sent(1).conversation_id).toBeNull();
});

it("does not send while it cannot check for that conversation", async () => {
  const first = next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  await first.error("internal");
  api.list.mockRejectedValue(new Error());
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await screen.findByText("Connection interrupted");
  expect(fetchMock).toHaveBeenCalledOnce();
});

it("aborts the old stream when switching conversations", async () => {
  api.list.mockResolvedValue(listed());
  api.detail.mockResolvedValue({ data: detail("Stored reply") });
  const stream = next();
  const { user } = show();
  await screen.findByRole("option", { name: "Backend" });
  await ask(user, "old question", 1);
  await user.selectOptions(screen.getByRole("combobox"), CID);
  await screen.findByText(/Stored reply/);
  await stream.token("LATE");
  await stream.done();
  expect(screen.queryByText(/LATE|old question/)).toBeNull();
  expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
});

it.each([
  [429, "You've reached today's chat limit. You can still search jobs."],
  [409, "This conversation is full. Start a new chat."],
])("explains a %i refusal and keeps the message", async (status, copy) => {
  fetchMock.mockResolvedValue(
    new Response("{}", { status, headers: { "Retry-After": "86400" } }),
  );
  const { user } = show();
  await ask(user, "python jobs", 1);
  await screen.findByText(copy);
  expect(input().value).toBe("python jobs");
  expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
});

it("clears the chat and cached conversations when data is deleted", async () => {
  api.list.mockResolvedValue(listed());
  const stream = next();
  const { user, client } = show();
  await screen.findByRole("option", { name: "Backend" });
  await ask(user, "python jobs", 1);
  await stream.token("Reply");
  await user.type(input(), "draft");
  // What the server answers once the account is gone.
  api.list.mockResolvedValue({ data: [] });
  act(() => {
    window.dispatchEvent(new Event("rk:private-data-cleared"));
  });
  expect(screen.queryByText("python jobs")).toBeNull();
  expect(screen.queryByText(/Reply/)).toBeNull();
  expect(input().value).toBe("");
  await waitFor(() =>
    expect(screen.queryByRole("option", { name: "Backend" })).toBeNull(),
  );
  expect(
    JSON.stringify(
      client
        .getQueryCache()
        .getAll()
        .map((q) => [q.queryKey, q.state.data]),
    ),
  ).not.toContain("Backend");
});

it("forgets a refused message once another is sent", async () => {
  fetchMock.mockResolvedValueOnce(new Response("{}", { status: 429 }));
  const { user } = show();
  await ask(user, "python jobs", 1);
  await screen.findByRole("alert");
  next();
  await user.type(input(), "{Enter}");
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  expect(transcript().querySelectorAll("li")).toHaveLength(1);
  expect(sent(1).turn_key).not.toBe(sent(0).turn_key);
});

it("starts over when the conversation is gone", async () => {
  api.list.mockResolvedValue(listed());
  api.detail.mockResolvedValue({ data: detail("Stored reply") });
  const { user } = show();
  await screen.findByRole("option", { name: "Backend" });
  await user.selectOptions(screen.getByRole("combobox"), CID);
  await screen.findByText(/Stored reply/);
  fetchMock.mockResolvedValueOnce(new Response("{}", { status: 404 }));
  await ask(user, "more", 1);
  await screen.findByText("Conversation not found.");
  expect(screen.queryByText(/Stored reply/)).toBeNull();
  expect(input().value).toBe("more");
});

it("offers Try again when the chat list cannot load", async () => {
  api.list.mockRejectedValueOnce(new Error()).mockResolvedValue(listed());
  const { user } = show();
  await screen.findByText("Couldn’t load your chats");
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await screen.findByRole("option", { name: "Backend" });
});

it("keeps the reply when an expired new chat is sent as a new guest", async () => {
  session.renewTo = "guest2";
  fetchMock.mockResolvedValueOnce(new Response("{}", { status: 401 }));
  const stream = next();
  const { user } = show();
  await ask(user, "python jobs", 2);
  await stream.token("Welcome back");
  await stream.done();
  await waitFor(() => expect(api.list.mock.calls.length).toBeGreaterThan(2));
  expect(transcript().textContent).toContain("Welcome back");
});

it("drops an old owner's conversation instead of sending into it", async () => {
  api.list.mockResolvedValue(listed());
  api.detail.mockResolvedValue({ data: detail("Stored reply") });
  const { user } = show();
  await screen.findByRole("option", { name: "Backend" });
  await user.selectOptions(screen.getByRole("combobox"), CID);
  await screen.findByText(/Stored reply/);
  session.renewTo = "guest2";
  fetchMock.mockResolvedValueOnce(new Response("{}", { status: 403 }));
  await ask(user, "more", 1);
  await screen.findByText("Your session changed. Send your message again.");
  expect(screen.queryByText(/Stored reply/)).toBeNull();
  expect(input().value).toBe("more");
});

it("links Chat and Profile from the header, behind a menu on narrow screens", async () => {
  const user = userEvent.setup();
  render(<SiteHeader />);
  expect(screen.getByRole("link", { name: "Chat" }).getAttribute("href")).toBe(
    "/chat",
  );
  expect(
    screen.getByRole("link", { name: "Profile" }).getAttribute("href"),
  ).toBe("/profile");
  const menu = screen.getByRole("button", { name: "Menu" });
  await user.click(menu);
  expect(menu.getAttribute("aria-expanded")).toBe("true");
  await user.keyboard("{Escape}");
  expect(menu.getAttribute("aria-expanded")).toBe("false");
  expect(document.activeElement).toBe(menu);
});

it("says when jobs were ranked in reduced mode", async () => {
  const stream = next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  await stream.jobs(7);
  await stream.token("One job");
  expect(screen.queryByText(/Smart ranking is unavailable/)).toBeNull();
  await stream.send("done", {
    conversation_id: CID,
    message_id: 2,
    degraded: true,
  });
  screen.getByText(/Smart ranking is unavailable/);
});

it("marks a job that closed since it was shown", async () => {
  const stream = next();
  const { user } = show();
  await ask(user, "that job again", 1);
  await stream.send("jobs", { items: [job(7), job(8)], closed_job_ids: [7] });
  await stream.done();
  expect(screen.getAllByRole("button", { name: "Save" })).toHaveLength(1);
});

it("lists a chat whose first reply was stopped", async () => {
  const stream = next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  await stream.token("Half");
  api.list.mockResolvedValue(listed());
  await user.click(screen.getByRole("button", { name: "Stop" }));
  await screen.findByRole("option", { name: "Backend" });
});

it("keeps focus on the card when saving fails and is retried", async () => {
  const stream = next();
  const { user } = show();
  await ask(user, "python jobs", 1);
  await stream.jobs(7);
  await stream.done();
  api.post.mockRejectedValueOnce(new Error()).mockResolvedValueOnce({});
  await user.click(screen.getByRole("button", { name: "Save" }));
  const again = await screen.findByRole("button", { name: "Retry" });
  const card = document.getElementById("job-7");
  expect(document.activeElement).toBe(card);
  await user.click(again);
  await screen.findByText("Job saved.");
  expect(document.activeElement).toBe(card);
});

it("moves focus to the chat list when loading is tried again", async () => {
  api.list.mockRejectedValueOnce(new Error()).mockResolvedValue(listed());
  const { user } = show();
  await user.click(await screen.findByRole("button", { name: "Try again" }));
  expect(document.activeElement).toBe(
    screen.getByRole("combobox", { name: "Conversation" }),
  );
  await screen.findByRole("option", { name: "Backend" });
});

it("shows compared jobs side by side, live and after a reload", async () => {
  const stream = next();
  const { user } = show();
  await ask(user, "compare them", 1);
  await stream.token("The first is closed.");
  await stream.send("jobs", {
    items: [job(8), { ...job(7), salary_min_lpa: 12, salary_max_lpa: 18 }],
    closed_job_ids: [8],
    compared_job_ids: [8, 7],
  });
  await stream.done();
  const check = () => {
    const table = within(screen.getByRole("table"));
    const heads = table.getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads).toEqual(["Engineer 8Closed", "Engineer 7"]);
    const salary = table.getByRole("row", { name: /^Salary/ });
    expect(
      within(salary)
        .getAllByRole("cell")
        .map((c) => c.textContent),
    ).toEqual(["Salary not stated", "₹12–18 LPA"]);
  };
  check();

  api.list.mockResolvedValue(listed());
  api.detail.mockResolvedValue({
    data: {
      id: CID,
      messages: [
        { id: 1, role: "user", content: "compare them", status: "complete" },
        {
          id: 2,
          role: "assistant",
          content: "The first is closed.",
          status: "complete",
          compared_job_ids: [8, 7],
        },
      ],
      jobs: [job(8), { ...job(7), salary_min_lpa: 12, salary_max_lpa: 18 }],
      closed_job_ids: [8],
    },
  });
  cleanup();
  const again = show();
  const option = await screen.findByRole("option", { name: "Backend" });
  await again.user.selectOptions(
    screen.getByRole("combobox", { name: "Conversation" }),
    option,
  );
  await screen.findByRole("table");
  check();
});
