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
}));
vi.mock("@/lib/session", () => ({
  guestSession: async () => ({ user: { id: "guest" } }),
}));
vi.mock("@/lib/api", () => ({
  recommendationsApiRecommendationsGet: api.feed,
  savedJobsApiSavedGet: api.saved,
}));
vi.mock("@/lib/api/@tanstack/react-query.gen", () => ({
  createInteractionApiInteractionsPostMutation: () => ({
    mutationFn: api.post,
  }),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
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
it("retains failed cards, retries and focuses the next result", async () => {
  api.feed.mockResolvedValueOnce(page([1, 2])).mockResolvedValue(page([2]));
  api.post.mockRejectedValueOnce(new Error()).mockResolvedValue({});
  const u = show();
  await u.click((await screen.findAllByText("Save"))[0]);
  await u.click(await screen.findByText("Retry"));
  await waitFor(() =>
    expect(document.activeElement).toBe(
      screen.getByRole("article", { name: "Engineer 2" }),
    ),
  );
  expect(screen.queryByText("Engineer 1")).toBeNull();
  expect(api.post.mock.calls[1][0].body).toEqual({
    action: "save",
    position: 1,
    search_log_id: "log",
    job_id: 1,
  });
});
it("cancels without posting, then submits only a selected reason", async () => {
  api.feed.mockResolvedValueOnce(page([1])).mockResolvedValue(page([]));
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
])("refreshes the order after %s", async (label, reason) => {
  api.feed
    .mockResolvedValueOnce(page([1, 2, 3]))
    .mockResolvedValue(page([3, 2]));
  api.post.mockResolvedValue({});
  const u = show();
  await u.click((await screen.findAllByText("Skip"))[0]);
  expect((screen.getByText("Skip job") as HTMLButtonElement).disabled).toBe(
    true,
  );
  await u.click(screen.getByLabelText(label));
  await u.click(screen.getByText("Skip job"));
  await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(2));
  expect(screen.getAllByRole("article")[0]).toBe(
    screen.getByRole("article", { name: "Engineer 3" }),
  );
  expect(api.post.mock.calls[0][0].body.reason).toEqual(reason);
});
it("retries a failed fetch and rejects untrusted links", async () => {
  api.feed
    .mockRejectedValueOnce(new Error())
    .mockResolvedValue({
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
  api.feed.mockResolvedValueOnce(page([1])).mockResolvedValue(page([]));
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
