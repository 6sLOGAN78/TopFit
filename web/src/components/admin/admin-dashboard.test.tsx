// @vitest-environment jsdom
// The real SDK and QueryClient against an in-memory API.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { AdminStats } from "@/lib/api";
import { client as apiClient } from "@/lib/api/client.gen";
import { changeSession, clearGuestSession } from "@/lib/session";
import { AdminDashboard, rateText } from "./admin-dashboard";

vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NOT_FOUND");
  },
}));

const session = (id: string) => ({
  user: { id, email: null, is_guest: true },
  csrf_token: "token",
});
const rate = (count: number, seen: number) => ({
  count,
  seen,
  rate: seen >= 20 ? count / seen : null,
});
const STATS: AdminStats = {
  days: 7,
  launch: {
    first_day: "2026-12-26",
    last_day: "2027-01-08",
    real_users: 4,
    target_users: 20,
    interactions: 31,
    target_interactions: 100,
  },
  online: {
    ctr_at_10: rate(6, 50),
    save_rate: rate(1, 3),
    skip_rate: rate(0, 60),
    searches: 9,
    sessions: 4,
    searches_per_session: 2.25,
  },
  llm: {
    month_usd: 0.53,
    month_limit_usd: 2,
    days: [
      { day: "2026-12-27", purpose: "rerank", calls: 3, cost_usd: 0.006 },
      { day: "2026-12-27", purpose: "agent_chat", calls: 2, cost_usd: 0.03 },
    ],
  },
  index: [
    { source: "lever", status: "active", jobs: 1200 },
    { source: "lever", status: "expired", jobs: 7 },
  ],
  runs: [
    {
      source: "lever",
      status: "failed",
      started_at: "2026-12-26T22:15:00Z",
      finished_at: null,
      fetched: 0,
      inserted: 0,
      updated: 0,
      expired: 0,
      failed: 1,
    },
  ],
};

let answer: () => Response;
let asked: string[];
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

beforeEach(() => {
  asked = [];
  answer = () => json(STATS);
  apiClient.setConfig({
    baseUrl: window.location.origin,
    fetch: (async (request: Request) => {
      const url = new URL(request.url);
      if (url.pathname === "/api/auth/guest") return json(session("a"));
      asked.push(url.pathname + url.search);
      return answer();
    }) as unknown as typeof fetch,
  });
});
afterEach(() => {
  cleanup();
  clearGuestSession();
  vi.restoreAllMocks();
});

function setup() {
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <AdminDashboard />
    </QueryClientProvider>,
  );
  return { user: userEvent.setup(), client };
}
const fact = (name: string) =>
  screen.getByText(name, { selector: "dt" }).nextElementSibling?.textContent;

it("writes a rate with its counts, and none on little data", () => {
  expect(rateText(rate(6, 50))).toBe("12% (6 of 50 seen)");
  expect(rateText(rate(0, 20))).toBe("0% (0 of 20 seen)");
  expect(rateText(rate(1, 3))).toBe("Not enough data yet (3 seen)");
});

it("shows every number and asks again for 28 days", async () => {
  const { user } = setup();
  await screen.findByRole("heading", { level: 1 });
  expect(fact("Real users")).toBe("4 of 20");
  expect(fact("Interactions")).toBe("31 of 100");
  expect(screen.getByText(/26 Dec to 8 Jan/)).toBeTruthy();
  expect(fact("Jobs opened from the top 10")).toBe("12% (6 of 50 seen)");
  expect(fact("Jobs saved")).toBe("Not enough data yet (3 seen)");
  expect(fact("Searches per visit")).toBe("2.3 (9 searches in 4 visits)");
  expect(screen.getByText("This month: $0.53 of $2.00")).toBeTruthy();
  const row = (table: string) =>
    within(screen.getByRole("table", { name: table })).getAllByRole("row")[1]
      .textContent;
  expect(row("AI cost per day")).toBe(
    "27 Dec5$0.036agent_chat $0.030, rerank $0.006",
  );
  expect(row("Jobs by source")).toBe("lever1,20070");
  // 22:15 UTC is 03:45 the next day in India.
  expect(row("Last 20 imports, times in IST")).toBe(
    "leverFailed27 Dec, 03:45–00001",
  );
  await user.click(screen.getByRole("button", { name: "28 days" }));
  await screen.findByRole("heading", { level: 1 });
  expect(asked).toEqual([
    "/api/admin/stats?days=7",
    "/api/admin/stats?days=28",
  ]);
});

it("says when there is nothing yet", async () => {
  answer = () =>
    json({
      ...STATS,
      launch: { ...STATS.launch, first_day: null, last_day: null },
      online: { ...STATS.online, searches: 0, searches_per_session: null },
      llm: { ...STATS.llm, days: [] },
      index: [],
      runs: [],
    } satisfies AdminStats);
  setup();
  await screen.findByText("The index is empty.");
  expect(screen.getByText("No imports yet.")).toBeTruthy();
  expect(screen.getByText("No AI calls in the last 7 days.")).toBeTruthy();
  expect(screen.getByText(/^Not started/)).toBeTruthy();
  expect(fact("Searches per visit")).toBe("No searches yet");
  expect(screen.queryByRole("table")).toBeNull();
});

it("offers to try again after an error", async () => {
  answer = () => json({ error: { code: "x", message: "" } }, 503);
  const { user } = setup();
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Couldn’t load the numbers",
  );
  answer = () => json(STATS);
  await user.click(screen.getByRole("button", { name: "Retry" }));
  await screen.findByText("Launch progress");
});

it("is the not-found page for everyone else", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  answer = () => json({ error: { code: "not_found", message: "" } }, 404);
  const seen: unknown[] = [];
  const caught = (event: ErrorEvent) => {
    seen.push(event.error?.message);
    event.preventDefault();
  };
  window.addEventListener("error", caught);
  setup();
  await vi.waitFor(() => expect(seen).toContain("NOT_FOUND"));
  window.removeEventListener("error", caught);
  expect(document.body.textContent).not.toMatch(/admin|TopFit/i);
});

it("drops the numbers when another person signs in", async () => {
  const { client } = setup();
  await screen.findByText("Launch progress");
  answer = () => new Promise<Response>(() => {}) as unknown as Response;
  act(() => changeSession(client, session("b")));
  expect(client.getQueryData(["private", "admin", "a", 7])).toBeUndefined();
});
