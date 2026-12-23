// @vitest-environment jsdom
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import RootLayout from "@/app/layout";
import { ThemeProvider } from "@/app/providers";
import { JobCard } from "@/components/search/job-card";
import { SettingsSheet } from "@/components/search/settings-sheet";
import { SkipLink } from "@/components/skip-link";
import { THEME_SCRIPT } from "@/lib/theme";
import type { JobResult } from "@/lib/api";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));
vi.mock("next/headers", () => ({
  headers: async () => new Headers({ "x-nonce": "test-nonce" }),
}));
vi.mock("next/font/google", () => ({ Inter: () => ({ variable: "inter" }) }));

/** The OS preference, which tests flip. */
const os = { dark: false, listeners: new Set<() => void>() };
function setOs(dark: boolean) {
  os.dark = dark;
  os.listeners.forEach((listener) => listener());
}

beforeEach(() => {
  vi.stubGlobal("matchMedia", () => ({
    get matches() {
      return os.dark;
    },
    addEventListener: (_: string, listener: () => void) =>
      os.listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) =>
      os.listeners.delete(listener),
  }));
});
afterEach(() => {
  cleanup();
  os.dark = false;
  os.listeners.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  delete document.documentElement.dataset.theme;
});

const theme = () => document.documentElement.dataset.theme;

async function openSettings() {
  const user = userEvent.setup();
  const view = render(
    <QueryClientProvider client={new QueryClient()}>
      <ThemeProvider>
        <SettingsSheet />
      </ThemeProvider>
    </QueryClientProvider>,
  );
  await user.click(screen.getByRole("button", { name: "Search settings" }));
  return { user, view };
}
const radio = (name: string) => screen.getByRole("radio", { name });
const checked = (name: string) => radio(name).getAttribute("aria-checked");

it("saves the chosen theme, writes no other key and reads it back", async () => {
  const set = vi.spyOn(Storage.prototype, "setItem");
  const { user, view } = await openSettings();
  expect(checked("System")).toBe("true");

  await user.click(radio("Dark"));
  expect(theme()).toBe("dark");
  expect(localStorage.getItem("rk-theme")).toBe("dark");

  view.unmount();
  delete document.documentElement.dataset.theme;
  const again = await openSettings();
  expect(checked("Dark")).toBe("true");
  expect(theme()).toBe("dark");

  await again.user.click(radio("Light"));
  await again.user.click(radio("System"));
  expect(set.mock.calls.map(([key]) => key)).toEqual([
    "rk-theme",
    "rk-theme",
    "rk-theme",
  ]);
});

it("follows the OS while System is selected, and not otherwise", async () => {
  const { user } = await openSettings();
  expect(theme()).toBe("light");
  act(() => setOs(true));
  expect(theme()).toBe("dark");
  act(() => setOs(false));
  expect(theme()).toBe("light");

  await user.click(radio("Dark"));
  act(() => setOs(true));
  act(() => setOs(false));
  expect(theme()).toBe("dark");
});

it("treats an unknown stored value as System", async () => {
  localStorage.setItem("rk-theme", "sepia");
  os.dark = true;
  await openSettings();
  expect(checked("System")).toBe("true");
  expect(theme()).toBe("dark");
});

it("keeps working when storage throws", async () => {
  const fail = () => {
    throw new Error("blocked");
  };
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(fail);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(fail);
  const { user } = await openSettings();
  expect(checked("System")).toBe("true");
  expect(theme()).toBe("light");
  await user.click(radio("Dark"));
  expect(checked("Dark")).toBe("true");
  expect(theme()).toBe("dark");
});

it("picks up a theme chosen in another tab", async () => {
  await openSettings();
  localStorage.setItem("rk-theme", "dark");
  act(() => {
    window.dispatchEvent(new StorageEvent("storage", { key: "rk-theme" }));
  });
  expect(theme()).toBe("dark");
  expect(checked("Dark")).toBe("true");

  localStorage.clear();
  act(() => {
    window.dispatchEvent(new StorageEvent("storage", { key: null }));
  });
  expect(theme()).toBe("light");
  expect(checked("System")).toBe("true");
});

it.each([
  ["dark", false, "dark"],
  ["light", true, "light"],
  [null, true, "dark"],
  [null, false, "light"],
  ["system", true, "dark"],
  ["sepia", false, "light"],
])(
  "the pre-paint script: stored %s, OS dark %s gives %s",
  (stored, dark, expected) => {
    if (stored) localStorage.setItem("rk-theme", stored);
    os.dark = dark;
    new Function(THEME_SCRIPT)();
    expect(theme()).toBe(expected);
  },
);

it("the pre-paint script survives storage throwing", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  os.dark = true;
  new Function(THEME_SCRIPT)();
  expect(theme()).toBe("dark");
});

it("the layout has the nonce'd script, the skip link first and one main", async () => {
  const html = renderToStaticMarkup(
    await RootLayout({ children: <p>page</p>, params: Promise.resolve({}) }),
  );
  const page = new DOMParser().parseFromString(html, "text/html");
  const script = page.querySelector("head script")!;
  expect(script.getAttribute("nonce")).toBe("test-nonce");
  expect(script.textContent).toBe(THEME_SCRIPT);
  const first = page.body.querySelector("a[href], button, input, [tabindex]")!;
  expect(first.textContent).toBe("Skip to main content");
  expect(first.getAttribute("href")).toBe("#main");
  const mains = page.querySelectorAll("main");
  expect(mains).toHaveLength(1);
  expect(mains[0].id).toBe("main");
  expect(mains[0].getAttribute("tabindex")).toBe("-1");
});

it("the skip link moves focus to main without touching the URL", () => {
  render(
    <>
      <SkipLink />
      <main id="main" tabIndex={-1} />
    </>,
  );
  const link = screen.getByRole("link", { name: "Skip to main content" });
  const followed = fireEvent.click(link);
  expect(followed).toBe(false);
  expect(document.activeElement).toBe(screen.getByRole("main"));
});

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory())
      return path.endsWith("components/ui") ? [] : sources(path);
    return /(?<!\.test)\.tsx$/.test(entry.name) ? [path] : [];
  });
}

it("routes and components use no fixed colours", () => {
  const src = join(process.cwd(), "src");
  const fixed =
    /#(?:[0-9a-fA-F]{3}){1,2}\b|\b(?:bg|text|border|ring|outline|fill|stroke|accent)-(?:white|black|(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d+)/g;
  const files = [
    ...sources(join(src, "app")),
    ...sources(join(src, "components")),
  ];
  expect(files.length).toBeGreaterThan(20);
  const found = files.flatMap((file) =>
    (readFileSync(file, "utf8").match(fixed) ?? []).map((m) => `${file}: ${m}`),
  );
  expect(found).toEqual([]);
});

const card: JobResult = {
  id: 1,
  title: "Engineer",
  company: "A".repeat(80),
  skills: [],
  matched_skills: [],
  cities: [],
  city: null,
  country_code: null,
  employment_type: "full_time",
  remote_type: "remote",
  remote_eligibility: "unknown",
  seniority: "mid",
  salary_min_lpa: null,
  salary_max_lpa: null,
  salary_is_estimate: false,
  ghost_reasons: [],
  source_display_name: "Board",
  posted_at: null,
  first_seen_at: "2026-11-01T00:00:00Z",
  last_seen_at: "2026-12-10T00:00:00Z",
  url: "https://example.com",
  why_matched: "",
  onsite_days_per_week: null,
  fit_label: "Strong fit",
} as unknown as JobResult;

it("job card statuses carry an icon and long names wrap", () => {
  render(<JobCard job={card} closed personal />);
  for (const text of ["Strong fit", "Closed", "Eligibility unknown"]) {
    const tag = screen.getByText(text);
    expect(tag.querySelector("svg[aria-hidden='true']")).not.toBeNull();
  }
  const company = screen.getByText(/A{80}/);
  expect(company.className).toContain("wrap-anywhere");
  expect(company.className).not.toContain("truncate");
});
