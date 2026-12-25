// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import About from "@/app/about/page";
import RootLayout from "@/app/layout";
import Privacy from "@/app/privacy/page";
import facts from "@/content/site-facts.json";

vi.mock("next/font/google", () => ({ Inter: () => ({ variable: "inter" }) }));
vi.mock("next/headers", () => ({ headers: async () => new Headers() }));
vi.mock("@/app/providers", () => ({
  Providers: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock("@/components/search/site-header", () => ({ SiteHeader: () => null }));

const original = structuredClone(facts);
afterEach(() => {
  cleanup();
  Object.assign(facts, structuredClone(original));
});

/** The page's text on one line. */
function text(page: React.ReactNode) {
  const { container } = render(page);
  return container.textContent!.replace(/\s+/g, " ");
}
const link = (name: string) =>
  screen.getByRole("link", { name }).getAttribute("href");

it("links the information pages in the footer of the layout", async () => {
  const html = renderToStaticMarkup(
    await RootLayout({ children: null } as LayoutProps<"/">),
  );
  const doc = new DOMParser().parseFromString(html, "text/html");
  const links = [...doc.querySelectorAll("footer a")];
  expect(links.map((a) => a.getAttribute("href"))).toEqual([
    "/",
    "/chat",
    "/onboarding",
    "/about",
    "/evals",
    "/privacy",
    "https://github.com/6sLOGAN78/TopFit",
  ]);
});

it("has the promised privacy headings", () => {
  render(<Privacy />);
  const names = screen
    .getAllByRole("heading", { level: 2 })
    .map((h) => h.textContent);
  expect(names).toEqual([
    "What we store",
    "Why",
    "Who else receives it",
    "How long we keep it",
    "How to delete it",
    "Cookies",
    "Contact",
  ]);
});

it("explains every stored group and every active use of the AI provider", () => {
  const page = text(<Privacy />);
  // An unknown group would throw while rendering.
  const terms = screen.getAllByRole("term").map((t) => t.textContent);
  expect(new Set(terms).size).toBe(terms.length);
  for (const { when, sends, active } of facts.ai.userPurposes)
    expect(page.includes(when) && page.includes(sends)).toBe(active);
  expect(page).toContain(facts.ai.provider);
  expect(page).toContain("use only providers that do not collect the text");
  expect(page).toContain("but without that request");
  cleanup();
  facts.ai.userPurposes.find((p) => p.active)!.noCollection = false;
  expect(text(<Privacy />)).not.toContain("do not collect the text");
});

it("takes every period from the facts", () => {
  Object.assign(facts.retention, {
    sessionDays: 1001,
    searchCookieDays: 1002,
    searchLogDays: 1003,
    searchLogMinDays: 1004,
    openedJobDays: 1005,
    finishedTaskDays: 1006,
    counterDays: 1007,
    backupDays: 1008,
    serverLogMegabytes: 1009,
    metricsDays: 1010,
  });
  const page = text(<Privacy />);
  for (let n = 1001; n <= 1010; n++) expect(page).toContain(String(n));
  expect(page.match(/\d+(?= days)/g)!.every((n) => Number(n) > 1000)).toBe(
    true,
  );
});

it("says what guests do not expect", () => {
  const page = text(<Privacy />);
  expect(page).toContain("your data stays without a time limit");
  expect(page).toContain("you can no longer delete it yourself");
  expect(page).toContain("things you deleted after it was made can come back");
  expect(page).toContain("do not post personal data");
  expect(link("GitHub issues page")).toBe(`${facts.repositoryUrl}/issues`);
  expect(page).not.toMatch(/\S+@\S+/);
});

it("links to the delete control", () => {
  render(<Privacy />);
  const section = screen
    .getByRole("heading", { name: "How to delete it" })
    .closest("section")!;
  expect(
    within(section).getByRole("link", { name: "profile page" }),
  ).toHaveProperty("pathname", "/profile");
});

const BACKUPS =
  "Backups are deleted within 31 days. If backups stop, the most recent one is kept until the service is restored or shut down.";

it("does not claim backups before they are on", () => {
  facts.features.backups = false;
  let page = text(<Privacy />);
  expect(page).toContain("We do not make backups yet.");
  expect(page).toContain(BACKUPS);
  cleanup();
  facts.features.backups = true;
  page = text(<Privacy />);
  expect(page).toContain(BACKUPS);
  expect(page).toContain("Stores our backups");
  expect(page).not.toMatch(/backups yet|not switched on|none today/);
});

it("does not claim Hacker News before it is on", () => {
  facts.features.hackerNews = false;
  expect(text(<Privacy />)).not.toContain("Hacker News");
  expect(text(<About />)).toContain("built but not switched on yet");
  cleanup();
  facts.features.hackerNews = true;
  expect(text(<Privacy />)).toContain("Public hiring posts from Hacker News");
  const about = text(<About />);
  expect(about).toContain("Jobs from Hacker News close 45 days after");
  expect(about).not.toContain("not switched on");
});

it("does not count a source that refuses us", () => {
  expect(text(<About />)).toContain(
    "We also try Internshala, but it blocks our server",
  );
  cleanup();
  facts.blockedSources = [];
  const page = text(<About />);
  expect(page).toMatch(/We read jobs from [^.]*Internshala/);
  expect(page).not.toContain("We also try");
});

it("shows the ranking weights, which add up to 100%", () => {
  render(<About />);
  const cells = screen.getAllByRole("cell").map((c) => parseInt(c.textContent));
  expect(cells).toHaveLength(Object.keys(facts.ranking.weights).length);
  expect(cells.reduce((a, b) => a + b)).toBe(100);
});

it("does not claim ranking steps that are off", () => {
  expect(text(<About />)).toMatch(/similar jobs apart.*similar to the ones/);
  cleanup();
  facts.ranking.mmrLambda = 1;
  facts.ranking.useFeedbackVector = false;
  expect(text(<About />)).not.toMatch(/similar jobs apart|similar to the ones/);
});

it("is honest about the evaluation", () => {
  const page = text(<About />);
  expect(page).toContain("AI graded the quality of our results, not people.");
  expect(page).toContain("almost no difference");
  expect(page).not.toMatch(/\bfast\b|instant|quick/i);
});
