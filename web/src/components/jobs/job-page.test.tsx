// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Page, { metadata } from "@/app/jobs/[id]/page";
import { JobCard } from "@/components/search/job-card";
import type { JobDetail, JobResult } from "@/lib/api";
import { JobPage } from "./job-page";

const api = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  open: vi.fn(),
}));
vi.mock("@/lib/session", () => ({
  guestSession: async () => ({ user: { id: "guest" } }),
  trackingClient: {},
}));
vi.mock("@/lib/api", () => ({
  getJobApiJobsJobIdGet: api.get,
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
});

const LOG = "2f8fad5b-d9cb-469f-a165-70867728950e";

const job = {
  id: 7,
  title: "Backend Engineer",
  company: "Acme",
  skills: ["python"],
  matched_skills: [],
  cities: ["Pune"],
  remote_type: "onsite",
  remote_eligibility: "unknown",
  ghost_reasons: [],
  salary_min_lpa: 10,
  salary_max_lpa: 20,
  salary_is_estimate: false,
  source: "greenhouse",
  source_display_name: "Greenhouse",
  posted_at: null,
  first_seen_at: "2026-11-01",
  last_seen_at: "2026-12-10",
  url: "https://example.com/job",
} as unknown as JobResult;

const own = {
  job_id: 7,
  source: "greenhouse",
  source_display_name: "Greenhouse",
  url: "https://example.com/job",
};

function detail(over: Partial<JobDetail> = {}): JobDetail {
  return {
    job,
    description: "Build things.",
    description_truncated: false,
    status: "open",
    canonical_id: 7,
    sources: [own],
    match: null,
    ...over,
  };
}

const searchMatch: JobDetail["match"] = {
  basis: "search",
  fit_label: "Good fit",
  reasons: ["Matches python"],
  missing_skills: ["kafka"],
  concerns: ["Salary range falls below your minimum"],
  features: [
    { name: "sem", contribution: 0.0512, maximum: 0.22 },
    { name: "skill", contribution: 0.2, maximum: 0.2 },
    { name: "feedback", contribution: 0, maximum: null },
  ],
  omitted: [],
};

function show(value?: JobDetail, searchLogId: string | null = null) {
  if (value) api.get.mockResolvedValue({ data: value });
  const user = userEvent.setup();
  const { container } = render(
    <QueryClientProvider client={new QueryClient()}>
      <JobPage id={7} searchLogId={searchLogId} />
    </QueryClientProvider>,
  );
  return { user, container };
}

it("shows hostile text literally", async () => {
  const text =
    '<script>alert(1)</script>\n<img src=x onerror="alert(1)">\n[apply](javascript:alert(1)) https://evil.example';
  const { container } = show(
    detail({
      description: text,
      job: { ...job, title: "<b>Boss</b>", url: "javascript:alert(1)" },
    }),
  );
  await screen.findByRole("heading", { name: "<b>Boss</b>" });
  const body = screen.getByText(/<script>/);
  expect(body.textContent).toBe(text);
  expect(body.childElementCount).toBe(0);
  expect(body.className).toContain("whitespace-pre-line");
  expect(body.className).toContain("wrap-anywhere");
  expect(container.querySelector("script, img, b")).toBeNull();
  // The unsafe job URL gets no link, and neither does the one in the text.
  expect(
    container.querySelector('a[target="_blank"], a[href*=":"]'),
  ).toBeNull();
});

it("credits and links the source of an open job", async () => {
  show(detail({ description_truncated: true }));
  const link = await screen.findByRole("link", { name: /View posting/ });
  expect(link.getAttribute("href")).toBe("https://example.com/job");
  expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  screen.getByText(/via Greenhouse/);
  screen.getByText("Acme · Pune");
  screen.getByText("₹10–20 LPA");
  screen.getByText(/gave only an excerpt/);
  expect(screen.queryByText("Also listed on")).toBeNull();
  expect(
    screen
      .getByRole("link", {
        name: "Create a profile to see how this job fits you",
      })
      .getAttribute("href"),
  ).toBe("/onboarding");
});

it("says when a job is closed and lists where it is still open", async () => {
  show(
    detail({
      status: "closed",
      sources: [
        { ...own, job_id: 8, source_display_name: "Lever" },
        { ...own, job_id: 9, source_display_name: "Bad", url: "data:x" },
      ],
    }),
  );
  await screen.findByText("This job is closed.");
  screen.getByRole("link", { name: /Original posting \(may be gone\)/ });
  expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  expect(screen.queryByText(/Create a profile/)).toBeNull();
  const list = within(screen.getByRole("list", { name: "Also listed on" }));
  expect(list.getAllByRole("listitem")).toHaveLength(2);
  expect(list.getAllByRole("link")).toHaveLength(1);
});

it("explains a rank from the user's own search, largest part first", async () => {
  show(detail({ match: searchMatch }), LOG);
  const list = await screen.findByRole("list", { name: "Match points" });
  expect(
    within(list)
      .getAllByRole("listitem")
      .map((li) => li.textContent),
  ).toEqual([
    "Skills 20 of 20 points",
    "Similar to your search 5.1 of 22 points",
    "Your saves and skips 0 points",
  ]);
  expect(api.get.mock.calls[0][0]).toMatchObject({
    path: { job_id: 7 },
    query: { search_log_id: LOG },
  });
  screen.getByText("Good fit");
  screen.getByText("Matches python");
  screen.getByText(/Missing skills · kafka/);
  screen.getByText(/Consider · Salary range/);
  screen.getByText(/not your chance of being hired/);
  expect(screen.queryByText(/left out here/)).toBeNull();
});

it("says what a profile match leaves out", async () => {
  const match = {
    ...searchMatch,
    basis: "profile" as const,
    fit_label: null,
    omitted: ["sem", "lex", "feedback", "role"],
  };
  const { user } = show(detail({ match }), LOG);
  await screen.findByText(
    /Text similarity and your saves are only compared within a list of results, so they are left out here\. The role could not/,
  );
  // The log was not accepted, so a save must not carry it: the API would refuse it.
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(api.post.mock.calls[0][0]).toEqual({
    body: { job_id: 7, action: "save", search_log_id: null },
  });
});

it("saves once and keeps focus on the button", async () => {
  api.post
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce({});
  const { user } = show(detail({ match: searchMatch }), LOG);
  await user.click(await screen.findByRole("button", { name: "Save" }));
  await screen.findByText(/Couldn’t save this job/);
  await user.click(screen.getByRole("button", { name: "Save" }));
  const saved = await screen.findByRole("button", { name: "Saved" });
  screen.getByText("Job saved.");
  expect(document.activeElement).toBe(saved);
  await user.click(saved);
  expect(api.post).toHaveBeenCalledTimes(2);
  expect(api.post.mock.calls[1][0].body.search_log_id).toBe(LOG);
});

it("shows Saved before the server answers, and says it afterwards", async () => {
  let finish: (value: unknown) => void = () => {};
  api.post.mockReturnValueOnce(new Promise((resolve) => (finish = resolve)));
  const { user } = show(detail({ match: searchMatch }), LOG);
  await user.click(await screen.findByRole("button", { name: "Save" }));
  await user.click(await screen.findByRole("button", { name: "Saved" }));
  expect(api.post).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("Job saved.")).toBeNull();
  finish({});
  await screen.findByText("Job saved.");
});

it("tells a missing job from a failed request", async () => {
  api.get.mockRejectedValueOnce({ error: { code: "not_found" } });
  show();
  await screen.findByRole("heading", { name: "We can’t find this job" });
  expect(
    screen.getByRole("link", { name: "Search jobs" }).getAttribute("href"),
  ).toBe("/");
  cleanup();

  api.get.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  api.get.mockResolvedValueOnce({ data: detail() });
  const { user } = show();
  await user.click(await screen.findByRole("button", { name: "Try again" }));
  await screen.findByRole("heading", { name: "Backend Engineer" });
});

it("reads the address safely and asks not to be indexed", async () => {
  expect(metadata.robots).toEqual({ index: false, follow: false });
  const props = async (id: string, from?: string | string[]) =>
    (
      await Page({
        params: Promise.resolve({ id }),
        searchParams: Promise.resolve({ from }),
      })
    ).props;
  expect(await props("7", LOG)).toEqual({ id: 7, searchLogId: LOG });
  expect(await props("7", "nope")).toEqual({ id: 7, searchLogId: null });
  expect(await props("7", [LOG, LOG])).toEqual({ id: 7, searchLogId: null });
  for (const bad of ["abc", "0", "-1", "1.5", "9".repeat(30)])
    expect((await props(bad)).id).toBeNull();

  render(
    <QueryClientProvider client={new QueryClient()}>
      <JobPage id={null} searchLogId={null} />
    </QueryClientProvider>,
  );
  screen.getByRole("heading", { name: "We can’t find this job" });
  await waitFor(() => expect(api.get).not.toHaveBeenCalled());
});

it("links a card title to the job page and keeps the external link", () => {
  const { rerender } = render(<JobCard job={job} searchLogId={LOG} />);
  const title = () => screen.getByRole("link", { name: "Backend Engineer" });
  expect(title().getAttribute("href")).toBe(`/jobs/7?from=${LOG}`);
  screen.getByRole("link", { name: /View posting/ });
  rerender(<JobCard job={job} />);
  expect(title().getAttribute("href")).toBe("/jobs/7");
});

it.each([LOG, null])(
  "records opening the posting only for a search (%s)",
  async (log) => {
    api.open.mockRejectedValue(new Error("offline"));
    const other = { ...own, job_id: 8, source_display_name: "Lever" };
    const { user } = show(detail({ sources: [own, other] }), log);
    await user.click(await screen.findByRole("link", { name: /View posting/ }));
    expect(api.open.mock.calls.map(([call]) => call.body)).toEqual(
      log ? [{ job_id: 7, action: "apply_click", search_log_id: LOG }] : [],
    );
    // A failed request changes nothing on the page.
    expect(screen.queryByRole("alert")).toBeNull();
  },
);
