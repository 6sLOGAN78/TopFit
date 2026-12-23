// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { readSearchParams } from "@/lib/search-params";
import { ResultsList } from "./results-list";

const api = vi.hoisted(() => ({
  session: vi.fn(),
  search: vi.fn(),
  seen: vi.fn(),
  open: vi.fn(),
}));
vi.mock("@/lib/session", () => ({
  guestSession: api.session,
  trackingClient: {},
}));
vi.mock("@/lib/api", () => ({
  createImpressionsApiInteractionsImpressionsPost: api.seen,
  createInteractionApiInteractionsPost: api.open,
}));
vi.mock("@/lib/api/@tanstack/react-query.gen", () => ({
  metaApiMetaGetOptions: () => ({
    queryKey: ["meta"],
    queryFn: async () => ({}),
  }),
  searchJobsApiJobsSearchGetInfiniteOptions: () => ({
    queryKey: [{ _id: "search" }],
    queryFn: api.search,
  }),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

function show() {
  const client = new QueryClient();
  api.search.mockResolvedValue({ items: [], next_cursor: null });
  render(
    <QueryClientProvider client={client}>
      <ResultsList
        state={readSearchParams(new URLSearchParams("q=python"))}
        onSearch={vi.fn()}
        onApply={vi.fn()}
      />
    </QueryClientProvider>,
  );
  return client;
}
it("waits for guest bootstrap and discards a prior owner on expiry", async () => {
  let resolve!: () => void;
  api.session.mockReturnValue(
    new Promise((done) => {
      resolve = () => done({ user: { id: "owner" } });
    }),
  );
  const client = show();
  expect(api.session).toHaveBeenCalledOnce();
  expect(api.search).not.toHaveBeenCalled();
  resolve();
  await screen.findByText("No open jobs match this search");
  expect(api.search.mock.calls[0][0].queryKey[0].tags).toEqual(["owner"]);
  await act(async () => {
    client.setQueryData(["private", "session"], null);
  });
  await vi.waitFor(() => expect(api.search).toHaveBeenCalledTimes(2));
  expect(api.search.mock.calls[1][0].queryKey[0].tags).toEqual(["anonymous"]);
});
it("still searches anonymously when bootstrap fails", async () => {
  api.session.mockRejectedValue(new Error());
  show();
  await screen.findByText("No open jobs match this search");
  expect(api.search.mock.calls[0][0].queryKey[0].tags).toEqual(["anonymous"]);
});

const button = (name: string) => screen.getByRole("button", { name });
const cards = () =>
  screen
    .queryAllByRole("article")
    .map((el) => Number(el.querySelector("h3")!.textContent!.split(" ")[1]));
const status = () =>
  document.querySelector('[aria-live="polite"]')!.textContent;
const cursors = () => api.search.mock.calls.map(([call]) => call.pageParam);
const END = "That's every match for this search.";
const EXPIRED = { error: { code: "http_error", message: "invalid_cursor" } };

function page(from: number, to: number, next_cursor: string | null = null) {
  const items = [];
  for (let id = from; id <= to; id++)
    items.push({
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
    });
  return { items, next_cursor };
}
const range = (from: number, to: number) =>
  Array.from({ length: to - from + 1 }, (_, i) => from + i);

async function list() {
  const user = userEvent.setup();
  api.session.mockResolvedValue({ user: { id: "owner" } });
  show();
  api.search.mockReset().mockResolvedValueOnce(page(1, 20, "one"));
  await screen.findByText("Engineer 20");
  return user;
}

it("announces the real number loaded and keeps going after a short page", async () => {
  const user = await list();
  expect(status()).toBe("20 jobs found");
  api.search
    .mockResolvedValueOnce(page(21, 27, "two"))
    .mockResolvedValueOnce(page(41, 41, "three"))
    .mockResolvedValueOnce(page(1, 0));
  await user.click(button("Load more jobs"));
  await waitFor(() => expect(status()).toBe("7 more jobs loaded"));
  expect(screen.queryByText(END)).toBeNull();
  await user.click(button("Load more jobs"));
  await waitFor(() => expect(status()).toBe("1 more job loaded"));
  expect(screen.queryByText(END)).toBeNull();
  await user.click(button("Load more jobs"));
  await screen.findByText(END);
  expect(status()).toBe("No more jobs");
  expect(cards()).toEqual([...range(1, 27), 41]);
  expect(screen.queryByRole("button", { name: "Load more jobs" })).toBeNull();
  expect(cursors().slice(1)).toEqual(["one", "two", "three"]);
});

it("keeps the cards when a page fails, and Retry asks for the same page", async () => {
  const user = await list();
  api.search
    .mockRejectedValueOnce(new Error())
    .mockRejectedValueOnce({ error: { message: "internal_error" } })
    .mockResolvedValueOnce(page(21, 22, "two"));
  await user.click(button("Load more jobs"));
  for (let tries = 1; tries <= 2; tries++) {
    await waitFor(() => expect(api.search).toHaveBeenCalledTimes(1 + tries));
    await screen.findByText("Couldn’t load more jobs");
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(cards()).toEqual(range(1, 20));
    expect(screen.queryByText(END)).toBeNull();
    // The button stays in place, so keyboard focus is not lost.
    expect(document.activeElement).toBe(button("Retry"));
    await user.click(button("Retry"));
  }
  await screen.findByText("Engineer 22");
  expect(cards()).toEqual(range(1, 22));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(document.activeElement).toBe(button("Load more jobs"));
  expect(cursors().slice(1)).toEqual(["one", "one", "one"]);
});

it("keeps the cards of an expired list and refreshes from page one", async () => {
  const user = await list();
  api.search
    .mockResolvedValueOnce(page(21, 40, "two"))
    .mockRejectedValueOnce(EXPIRED);
  await user.click(button("Load more jobs"));
  await screen.findByText("Engineer 40");
  await user.click(button("Load more jobs"));
  await screen.findByText("This list has expired.");
  expect(screen.getAllByRole("alert")).toHaveLength(1);
  expect(cards()).toEqual(range(1, 40));
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();

  api.search.mockResolvedValueOnce(page(50, 60, "new"));
  await user.click(button("Refresh results"));
  await screen.findByText("Engineer 60");
  expect(cards()).toEqual(range(50, 60));
  expect(status()).toBe("11 jobs found");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(document.activeElement).toBe(
    screen.getByRole("heading", { name: "Top matches" }),
  );
  const asked = cursors();
  expect(asked).toHaveLength(4);
  expect(asked[3]).toEqual(asked[0]);

  api.search.mockResolvedValueOnce(page(61, 61));
  await user.click(button("Load more jobs"));
  await screen.findByText("Engineer 61");
  expect(cursors()[4]).toBe("new");
});

it("offers a retry when the refresh itself fails", async () => {
  const user = await list();
  api.search.mockRejectedValueOnce(EXPIRED).mockRejectedValueOnce(new Error());
  await user.click(button("Load more jobs"));
  await user.click(await screen.findByText("Refresh results"));
  await screen.findByText("Search didn't load");
  api.search.mockResolvedValueOnce(page(1, 2));
  await user.click(button("Retry search"));
  await screen.findByText("Engineer 2");
  expect(cards()).toEqual([1, 2]);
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

it("links results to their search and records views and opens", async () => {
  everythingInView();
  const user = userEvent.setup();
  api.session.mockResolvedValue({ user: { id: "owner" } });
  show();
  api.search
    .mockReset()
    .mockResolvedValueOnce({ ...page(1, 2, "one"), search_log_id: "log" })
    .mockResolvedValueOnce({ ...page(5, 5), search_log_id: "log" });
  await user.click(await screen.findByText("Load more jobs"));
  // Jobs 3 and 4 closed in between. The server knows the position of job 5; we do not.
  const title = await screen.findByRole("link", { name: "Engineer 5" });
  expect(title.getAttribute("href")).toBe("/jobs/5?from=log");
  title.focus();
  await user.keyboard("{Enter}");
  await user.click(screen.getAllByRole("link", { name: /^View posting/ })[0]);
  expect(sent(api.open)).toEqual([
    { job_id: 5, action: "click", search_log_id: "log" },
    { job_id: 1, action: "apply_click", search_log_id: "log" },
  ]);
  await lookAtAll();
  expect(sent(api.seen)).toEqual([
    { search_log_id: "log", job_ids: [1, 2, 5] },
  ]);
});

it("records nothing for a search that belongs to nobody", async () => {
  everythingInView();
  api.session.mockRejectedValue(new Error());
  show();
  api.search
    .mockReset()
    .mockResolvedValue({ ...page(1, 1), search_log_id: "log" });
  const title = await screen.findByRole("link", { name: "Engineer 1" });
  expect(title.getAttribute("href")).toBe("/jobs/1");
  await userEvent.setup().click(title);
  await lookAtAll();
  expect(api.seen).not.toHaveBeenCalled();
  expect(api.open).not.toHaveBeenCalled();
});
