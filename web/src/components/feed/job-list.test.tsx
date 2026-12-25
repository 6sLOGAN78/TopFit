// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { JobList } from "./job-list";

const api = vi.hoisted(() => ({
  feed: vi.fn(),
  saved: vi.fn(),
  post: vi.fn(),
  seen: vi.fn(),
  open: vi.fn(),
}));
vi.mock("@/lib/session", () => ({
  guestSession: async () => ({ user: { id: "guest" } }),
  trackingClient: {},
}));
vi.mock("@/lib/api", () => ({
  recommendationsApiRecommendationsGet: api.feed,
  savedJobsApiSavedGet: api.saved,
  createImpressionsApiInteractionsImpressionsPost: api.seen,
  createInteractionApiInteractionsPost: api.open,
}));
vi.mock("@/lib/api/@tanstack/react-query.gen", () => ({
  createInteractionApiInteractionsPostMutation: () => ({
    mutationFn: api.post,
  }),
}));
afterEach(() => {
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
    remote_eligibility: "unknown",
    ghost_reasons: [],
    source_display_name: "Board",
    first_seen_at: "2026-11-01",
    last_seen_at: "2026-12-10",
    url: "https://example.com",
    fit_label: "Good fit",
    reasons: ["Matches Python"],
    missing_skills: ["SQL"],
    concerns: ["On-site"],
  };
}
function page(ids: number[], next_cursor: string | number | null = null) {
  return {
    data: {
      items: ids.map(job),
      next_cursor,
      search_log_id: "log",
      degraded: true,
    },
  };
}
function show(saved = false) {
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <JobList saved={saved} />
    </QueryClientProvider>,
  );
  return user;
}
it("paginates the feed without duplicates and explains gaps", async () => {
  api.feed
    .mockResolvedValueOnce(page([1], "abc"))
    .mockResolvedValueOnce(page([1, 2]));
  const u = show();
  await screen.findByText("Salary not listed");
  screen.getByText("Eligibility unknown");
  screen.getByText(/Missing skills.*SQL/);
  screen.getByText(/Showing matches based/);
  await u.click(screen.getByText("Load more"));
  await screen.findByText("Engineer 2");
  expect(screen.getAllByRole("article")).toHaveLength(2);
  expect(api.feed.mock.calls[1][0].query.cursor).toBe("abc");
});
it("keeps closed saved jobs but removes Open and paginates", async () => {
  api.saved
    .mockResolvedValueOnce({
      data: { items: [{ ...job(1), closed: true }], next_cursor: 3 },
    })
    .mockResolvedValueOnce(page([1, 2]));
  const u = show(true);
  await screen.findByText("Closed");
  expect(screen.queryByRole("link", { name: /Open/ })).toBeNull();
  await u.click(screen.getByText("Load more"));
  await screen.findByText("Engineer 2");
  expect(screen.getAllByRole("article")).toHaveLength(2);
});
const card = (id: number) =>
  screen.getByRole("article", { name: "Engineer " + id });
const cards = () =>
  screen
    .queryAllByRole("article")
    .map((el) => Number(el.querySelector("h3")!.textContent!.split(" ")[1]));
const bodies = () => api.post.mock.calls.map(([call]) => call.body);
const status = () =>
  document.querySelector('.sr-only[role="status"]')!.textContent;
const focused = (el: () => HTMLElement) =>
  waitFor(() => expect(document.activeElement).toBe(el()));
const undoButton = () => screen.getByRole("button", { name: "Undo" });

it("retains a failed card, retries, then offers Undo in its place", async () => {
  api.feed.mockResolvedValueOnce(page([1, 2, 3]));
  api.post.mockRejectedValueOnce(new Error()).mockResolvedValue({});
  const u = show();
  await u.click((await screen.findAllByText("Save"))[1]);
  await focused(() => screen.getByRole("button", { name: "Retry" }));
  expect(cards()).toEqual([1, 2, 3]);
  expect(status()).toBe("");
  await u.click(screen.getByText("Retry"));
  await focused(undoButton);
  expect(status()).toBe("Job saved.");
  expect(cards()).toEqual([1, 3]);
  const between = Node.DOCUMENT_POSITION_FOLLOWING;
  expect(card(1).compareDocumentPosition(undoButton()) & between).toBeTruthy();
  expect(undoButton().compareDocumentPosition(card(3)) & between).toBeTruthy();
  const save = {
    action: "save",
    position: 2,
    search_log_id: "log",
    job_id: 2,
  };
  expect(bodies()).toEqual([save, save]);

  await u.click(undoButton());
  await focused(() => card(2));
  expect(cards()).toEqual([1, 2, 3]);
  expect(status()).toBe("");
  expect(screen.queryByText("Undo")).toBeNull();
  expect(bodies()[2]).toEqual({ ...save, action: "unsave", reason: null });
  expect(api.feed).toHaveBeenCalledTimes(1);
});
it("retries a failed Undo and keeps one Undo row", async () => {
  api.feed.mockResolvedValueOnce(page([1, 2, 3]));
  api.post.mockResolvedValue({});
  const u = show();
  await u.click((await screen.findAllByText("Save"))[0]);
  await focused(undoButton);
  await u.click(screen.getAllByText("Save")[0]);
  await waitFor(() => expect(cards()).toEqual([3]));
  await focused(undoButton);
  api.post.mockRejectedValueOnce(new Error());
  await u.click(undoButton());
  await focused(() => screen.getByRole("button", { name: "Retry" }));
  expect(cards()).toEqual([3]);
  await u.click(screen.getByText("Retry"));
  await focused(() => card(2));
  // The first job stays saved: only the last action can be undone here.
  expect(cards()).toEqual([2, 3]);
  expect(bodies().map((b) => [b.job_id, b.action])).toEqual([
    [1, "save"],
    [2, "save"],
    [2, "unsave"],
    [2, "unsave"],
  ]);
});
it("shows a save at once and takes it back when it fails", async () => {
  let fail: (error: Error) => void = () => {};
  api.feed.mockResolvedValueOnce(page([1, 2, 3]));
  api.post.mockReturnValueOnce(new Promise((_, reject) => (fail = reject)));
  const u = show();
  await u.click((await screen.findAllByText("Save"))[1]);
  await focused(undoButton);
  expect(cards()).toEqual([1, 3]);
  // Not confirmed yet, so it is not read aloud, and Undo waits. After a failure it is not needed.
  expect(status()).toBe("");
  await u.click(undoButton());
  expect(api.post).toHaveBeenCalledTimes(1);
  fail(new Error());
  await focused(() => screen.getByRole("button", { name: "Retry" }));
  expect(cards()).toEqual([1, 2, 3]);
  expect(screen.queryByText("Undo")).toBeNull();
  expect(api.post).toHaveBeenCalledTimes(1);
});
it("sends an early Undo once the save is stored", async () => {
  let finish: (value: unknown) => void = () => {};
  api.feed.mockResolvedValueOnce(page([1, 2, 3]));
  api.post
    .mockReturnValueOnce(new Promise((resolve) => (finish = resolve)))
    .mockResolvedValue({});
  const u = show();
  await u.click((await screen.findAllByText("Save"))[1]);
  await focused(undoButton);
  await u.click(undoButton());
  expect(bodies().map((b) => b.action)).toEqual(["save"]);
  finish({});
  await focused(() => card(2));
  expect(cards()).toEqual([1, 2, 3]);
  expect(bodies().map((b) => b.action)).toEqual(["save", "unsave"]);
});
it("keeps a removed job away when more jobs load", async () => {
  let more: (value: unknown) => void = () => {};
  api.feed
    .mockResolvedValueOnce(page([1, 2], "abc"))
    .mockReturnValueOnce(new Promise(() => {}))
    .mockReturnValueOnce(new Promise((resolve) => (more = resolve)));
  api.post.mockResolvedValue({});
  const u = show();
  await u.click(await screen.findByText("Load more"));
  await u.click(screen.getAllByText("Save")[0]);
  await focused(undoButton);
  // The page that was loading started from the old list, so it is asked for again.
  await waitFor(() => expect(api.feed).toHaveBeenCalledTimes(3));
  expect(api.feed.mock.calls[2][0].query.cursor).toBe("abc");
  more(page([1, 3]));
  await waitFor(() => expect(cards()).toEqual([2, 3]));
  await u.click(undoButton());
  await focused(() => card(1));
  expect(cards()).toEqual([1, 2, 3]);
});
it("removes open and closed saved jobs, with Undo", async () => {
  api.saved.mockResolvedValueOnce({
    data: {
      items: [{ ...job(1), closed: true }, job(2)],
      next_cursor: null,
    },
  });
  api.post.mockResolvedValue({});
  const u = show(true);
  await u.click((await screen.findAllByText("Remove"))[0]);
  await focused(undoButton);
  expect(status()).toBe("Removed from saved.");
  expect(cards()).toEqual([2]);
  await u.click(undoButton());
  await focused(() => card(1));
  expect(cards()).toEqual([1, 2]);
  screen.getByText("Closed");
  for (const count of [1, 0]) {
    await u.click(screen.getAllByText("Remove")[0]);
    await waitFor(() => expect(cards()).toHaveLength(count));
    await focused(undoButton);
  }
  await screen.findByText("No saved jobs yet");
  expect(bodies().map((b) => [b.job_id, b.action])).toEqual([
    [1, "unsave"],
    [1, "save"],
    [1, "unsave"],
    [2, "unsave"],
  ]);
  expect(api.saved).toHaveBeenCalledTimes(1);
});
it("cancels without posting, then submits only a selected reason", async () => {
  api.feed.mockResolvedValueOnce(page([1]));
  api.post.mockResolvedValue({});
  const u = show();
  const trigger = await screen.findByText("Skip");
  await u.click(trigger);
  expect(screen.getAllByRole("radio")).toHaveLength(5);
  await u.keyboard("{Escape}");
  await waitFor(() => expect(document.activeElement).toBe(trigger));
  expect(api.post).not.toHaveBeenCalled();
  await u.click(trigger);
  await u.click(screen.getByLabelText("Wrong location"));
  await u.click(screen.getByText("Skip job"));
  await screen.findByText("No more matches");
  expect(api.post.mock.calls[0][0].body.reason).toBe("wrong_location");
});
it("offers onboarding for guests without a profile", async () => {
  api.feed.mockRejectedValue({ error: { message: "profile_required" } });
  show();
  await screen.findByText("Create your profile");
});

it.each([
  ["Too senior", "too_senior"],
  ["Wrong location", "wrong_location"],
])("skips in place as %s and undoes it", async (label, reason) => {
  api.feed.mockResolvedValueOnce(page([1, 2, 3]));
  api.post.mockResolvedValue({});
  const u = show();
  await u.click((await screen.findAllByText("Skip"))[0]);
  expect((screen.getByText("Skip job") as HTMLButtonElement).disabled).toBe(
    true,
  );
  await u.click(screen.getByLabelText(label));
  await u.click(screen.getByText("Skip job"));
  await focused(undoButton);
  expect(status()).toBe("Job skipped.");
  expect(cards()).toEqual([2, 3]);
  await u.click(undoButton());
  await focused(() => card(1));
  expect(cards()).toEqual([1, 2, 3]);
  expect(bodies().map((b) => [b.action, b.reason])).toEqual([
    ["skip", reason],
    ["unskip", null],
  ]);
  expect(api.feed).toHaveBeenCalledTimes(1);
});
it("retries a failed fetch and rejects untrusted links", async () => {
  api.feed.mockRejectedValueOnce(new Error()).mockResolvedValue({
    data: {
      items: [{ ...job(1), url: "javascript:alert(1)" }],
      next_cursor: null,
    },
  });
  const u = show();
  await u.click(await screen.findByText("Try again"));
  await screen.findByText("Engineer 1");
  expect(screen.queryByRole("link", { name: /Open/ })).toBeNull();
});
it("updates Saved once when both views are mounted", async () => {
  api.feed.mockResolvedValueOnce(page([1]));
  api.saved.mockResolvedValueOnce(page([])).mockResolvedValue(page([1]));
  api.post.mockResolvedValue({});
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <JobList />
      <JobList saved />
    </QueryClientProvider>,
  );
  await screen.findByText("No saved jobs yet");
  await user.click(await screen.findByText("Save"));
  await screen.findByText("Saved");
  await screen.findByText("No more matches");
  expect(screen.getAllByText("Engineer 1")).toHaveLength(1);
});

const EXPIRED = { error: { code: "http_error", message: "invalid_cursor" } };
const button = (name: string) => screen.getByRole("button", { name });
const cursorsOf = (mock: typeof api.feed) =>
  mock.mock.calls.map(([call]) => call.query.cursor);

it("announces how many jobs were added and keeps going after a short page", async () => {
  api.feed
    .mockResolvedValueOnce(page([1, 2], "one"))
    .mockResolvedValueOnce(page([2, 3], "two"))
    .mockResolvedValueOnce(page([]));
  const u = show();
  await u.click(await screen.findByText("Load more"));
  await waitFor(() => expect(status()).toBe("1 more job loaded"));
  expect(screen.queryByText("No more matches")).toBeNull();
  await u.click(screen.getByText("Load more"));
  await screen.findByText("No more matches");
  expect(status()).toBe("No more jobs");
  expect(cards()).toEqual([1, 2, 3]);
});
it("keeps the cards when a page fails, and Retry asks for the same page", async () => {
  api.feed
    .mockResolvedValueOnce(page([1, 2], "one"))
    .mockRejectedValueOnce(new Error())
    .mockResolvedValueOnce(page([3], "two"));
  const u = show();
  await u.click(await screen.findByText("Load more"));
  await screen.findByText("Couldn’t load more jobs");
  expect(cards()).toEqual([1, 2]);
  expect(document.activeElement).toBe(button("Retry"));
  await u.click(button("Retry"));
  await screen.findByText("Engineer 3");
  expect(cards()).toEqual([1, 2, 3]);
  expect(document.activeElement).toBe(button("Load more"));
  expect(cursorsOf(api.feed)).toEqual([null, "one", "one"]);
});
it.each([
  ["feed", false, "Save", "Job saved."],
  ["saved list", true, "Remove", "Removed from saved."],
])(
  "refreshes an expired %s without bringing a handled job back",
  async (_, saved, action, done) => {
    const source = saved ? api.saved : api.feed;
    source
      .mockResolvedValueOnce(page([1, 2, 3], saved ? 7 : "one"))
      .mockRejectedValueOnce(EXPIRED);
    api.post.mockResolvedValue({});
    const u = show(saved);
    await u.click((await screen.findAllByText(action))[0]);
    await focused(undoButton);
    await u.click(screen.getByText("Load more"));
    await screen.findByText("This list has expired.");
    expect(cards()).toEqual([2, 3]);

    // Undo and further actions still work, and the message stays.
    await u.click(undoButton());
    await focused(() => card(1));
    expect(cards()).toEqual([1, 2, 3]);
    await u.click(screen.getAllByText(action)[1]);
    await focused(undoButton);
    expect(cards()).toEqual([1, 3]);
    expect(status()).toBe(done);
    screen.getByText("This list has expired.");
    expect(screen.queryByText("Load more")).toBeNull();

    source.mockResolvedValueOnce(page([3, 1, 9], saved ? 8 : "new"));
    await u.click(button("Refresh results"));
    await screen.findByText("Engineer 9");
    expect(cards()).toEqual([3, 1, 9]);
    expect(screen.queryByText("Undo")).toBeNull();
    expect(screen.queryByText("This list has expired.")).toBeNull();
    // Focus goes to the heading and stays there, although card 1 had it last.
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { level: 1 }),
    );
    expect(cursorsOf(source)).toEqual([null, saved ? 7 : "one", null]);

    source.mockResolvedValueOnce(page([10]));
    await u.click(screen.getByText("Load more"));
    await screen.findByText("Engineer 10");
    expect(cursorsOf(source)[3]).toBe(saved ? 8 : "new");
  },
);
it("cannot refresh while a save is on its way", async () => {
  let finish: (value: unknown) => void = () => {};
  api.feed
    .mockResolvedValueOnce(page([1, 2], "one"))
    .mockRejectedValueOnce(EXPIRED)
    .mockResolvedValueOnce(page([2]));
  api.post.mockReturnValueOnce(new Promise((resolve) => (finish = resolve)));
  const u = show();
  await u.click(await screen.findByText("Load more"));
  await screen.findByText("This list has expired.");
  await u.click(screen.getAllByText("Save")[0]);
  await u.click(button("Refresh results"));
  expect(api.feed).toHaveBeenCalledTimes(2);
  finish({});
  await waitFor(() => expect(status()).toBe("Job saved."));
  await u.click(button("Refresh results"));
  await waitFor(() => expect(cards()).toEqual([2]));
});
it("shows the expired message when a restarted page is refused", async () => {
  api.feed
    .mockResolvedValueOnce(page([1, 2], "one"))
    .mockReturnValueOnce(new Promise(() => {}))
    .mockRejectedValueOnce(EXPIRED);
  api.post.mockResolvedValue({});
  const u = show();
  await u.click(await screen.findByText("Load more"));
  await u.click(screen.getAllByText("Save")[0]);
  await screen.findByText("This list has expired.");
  expect(cards()).toEqual([2]);
  expect(status()).toBe("Job saved.");
});

/** Every card is in view at once, for longer than the second that counts, then all go. */
async function lookAtAll() {
  await new Promise((resolve) => setTimeout(resolve, 1100));
  cleanup();
}
function everythingInView() {
  api.seen.mockResolvedValue({});
  api.open.mockResolvedValue({});
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(private report: (entries: object[]) => void) {}
      observe(target: Element) {
        this.report([{ target, intersectionRatio: 1 }]);
      }
      unobserve() {}
      disconnect() {}
    },
  );
}
const sent = (fn: { mock: { calls: { body: unknown }[][] } }) =>
  fn.mock.calls.map(([call]) => call.body);

it("links feed cards to their search and records views and opens", async () => {
  everythingInView();
  api.feed.mockResolvedValue(page([1, 2, 3]));
  api.post.mockResolvedValue({});
  const u = show();
  // A job that leaves before its second is up was not seen.
  await u.click((await screen.findAllByText("Save"))[1]);
  await focused(undoButton);
  const title = screen.getByRole("link", { name: "Engineer 3" });
  expect(title.getAttribute("href")).toBe("/jobs/3?from=log");
  await u.click(title);
  await u.click(screen.getAllByRole("link", { name: /^Open/ })[0]);
  expect(sent(api.open)).toEqual([
    { job_id: 3, action: "click", search_log_id: "log" },
    { job_id: 1, action: "apply_click", search_log_id: "log" },
  ]);
  await lookAtAll();
  expect(sent(api.seen)).toEqual([{ search_log_id: "log", job_ids: [1, 3] }]);
});
it("never links or records saved jobs as search results", async () => {
  everythingInView();
  api.saved.mockResolvedValue({
    data: { items: [job(1)], next_cursor: null },
  });
  const u = show(true);
  const title = await screen.findByRole("link", { name: "Engineer 1" });
  expect(title.getAttribute("href")).toBe("/jobs/1");
  await u.click(title);
  await u.click(screen.getByRole("link", { name: /^Open/ }));
  await lookAtAll();
  expect(api.seen).not.toHaveBeenCalled();
  expect(api.open).not.toHaveBeenCalled();
});
