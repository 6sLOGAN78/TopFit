// Route x state x width x theme checks in a real browser, against a mocked API.
// The method and its limits are in docs/evals/accessibility.md.
import AxeBuilder from "@axe-core/playwright";
import {
  expect,
  test as base,
  type Locator,
  type Page,
} from "@playwright/test";
import {
  installMocks,
  LOG_ID,
  MATRIX,
  type Route_,
  type RouteState,
} from "./fixtures/api-mocks";

const WIDTHS = [360, 768, 1280];
const THEMES = ["light", "dark"] as const;
type Theme = (typeof THEMES)[number];
const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

/** Every test also fails on a console error, page error, CSP violation or stray request. */
const test = base.extend<{ problems: string[] }>({
  problems: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on("console", (message) => {
        // The browser reports the failures that the error states are given.
        const { pathname, searchParams } = new URL(
          message.location().url || "about:blank",
        );
        const expected =
          /^Failed to load resource: .*\b(401|403|404|422|503)\b/.test(
            message.text(),
          ) &&
          (/^\/api\/jobs\/\d+$/.test(pathname) ||
            searchParams.has("cursor") ||
            pathname === "/api/auth/login" ||
            pathname === "/api/admin/stats" ||
            pathname.startsWith("/api/interactions"));
        if (message.type() === "error" && !expected)
          problems.push(`console: ${message.text()}`);
      });
      page.on("pageerror", (error) =>
        problems.push(`page error: ${error.message}`),
      );
      await page.addInitScript(() => {
        document.addEventListener("securitypolicyviolation", (event) =>
          console.error(
            `securitypolicyviolation ${event.violatedDirective} ${event.blockedURI}`,
          ),
        );
      });
      await use(problems);
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});

type State = {
  path: string;
  /** True once the page has rendered far enough to be used. */
  loaded: (page: Page) => Locator;
  /** Steps that bring the loaded page into the state. */
  act?: (page: Page) => Promise<void>;
  /** Holds only in this state. Checked before and again after the audits. */
  holds: (page: Page) => Promise<void>;
};

const heading = (name: string) => (page: Page) =>
  page.getByRole("heading", { name });
const visible = (page: Page, text: string | RegExp) =>
  expect(page.getByText(text).first()).toBeVisible();
const articles = (page: Page, count: number) =>
  expect(page.getByRole("article")).toHaveCount(count);
const SIMPLE_RULES = "Using simple search rules";
const FEED_DEGRADED = "Showing matches based on your skills and preferences.";
const QUESTION = "What kind of job are you looking for?";
const RESULTS = "/?q=backend+python";

const undoButton = (page: Page) =>
  page.getByRole("button", { name: "Undo", exact: true });

/** Skip the first job with the keyboard. The dialog must not take focus back from Undo. */
async function skipFirst(page: Page) {
  await page.getByRole("button", { name: "Skip", exact: true }).first().focus();
  await page.keyboard.press("Enter");
  const popup = page.getByRole("dialog");
  await popup.getByRole("radio", { name: "Not interested" }).press("Space");
  await popup.getByRole("button", { name: "Skip job" }).press("Enter");
  await expect(popup).toHaveCount(0);
  await expect(undoButton(page)).toBeFocused();
}

async function ask(page: Page) {
  const box = page.getByRole("textbox", { name: QUESTION });
  await box.fill("backend python roles");
  await box.press("Enter");
}

const chatLoaded = (page: Page) =>
  page.getByRole("textbox", { name: QUESTION });
const profileLoaded = heading("What I remember");
const field = (page: Page, name: string) =>
  page.getByRole("textbox", { name, exact: true });
/** Fill in the account form with the keyboard and send it. */
async function enterDetails(page: Page) {
  await field(page, "Email").fill("asha@example.com");
  await field(page, "Password").fill("correct horse battery");
  await field(page, "Password").press("Enter");
}
async function toLogin(page: Page) {
  await page.getByRole("button", { name: "Log in instead" }).press("Enter");
  await expect(page.getByRole("heading", { name: "Log in" })).toBeFocused();
}
const deleteButton = (page: Page) =>
  page.getByRole("button", { name: "Delete memory: Prefers Pune" });

const LEFT_OUT = /are only compared within a list of results/;
const jobTitle = heading("Senior Backend Engineer, Payments Platform");
const matchPoints = (page: Page) =>
  page.getByRole("list", { name: "Match points" }).getByRole("listitem");
const saveButton = (page: Page) =>
  page.getByRole("button", { name: "Save", exact: true });

const EXPIRED = "This list has expired.";
/** Ask for the next page, which fails. The button keeps focus and takes another role. */
async function failNextPage(page: Page, load: string, then: string) {
  await page.getByRole("button", { name: load, exact: true }).press("Enter");
  await expect(
    page.getByRole("button", { name: then, exact: true }),
  ).toBeFocused();
}
async function failedPage(page: Page, text: string, button: string) {
  await visible(page, text);
  await articles(page, 2);
  await expect(page.getByRole("button", { name: button })).toBeVisible();
}

async function footerLinks(page: Page) {
  const links = page.getByRole("contentinfo").getByRole("link");
  await expect(links).toHaveText([
    "Search",
    "Chat",
    "Upload a resume",
    "About",
    "Test results",
    "Privacy",
    "Source code",
  ]);
}

const STATES: { [R in Route_]: Record<RouteState<R>, State> } = {
  search: {
    initial: {
      path: "/",
      loaded: (page) => page.getByText("open jobs in the index"),
      holds: (page) => visible(page, "Find open jobs that fit you"),
    },
    results: {
      path: RESULTS,
      loaded: (page) => page.getByRole("article").first(),
      holds: async (page) => {
        await articles(page, 2);
        await expect(page.getByText(SIMPLE_RULES)).toHaveCount(0);
      },
    },
    empty: {
      path: RESULTS,
      loaded: (page) => page.getByText("No open jobs match this search"),
      holds: (page) => articles(page, 0),
    },
    degraded: {
      path: RESULTS,
      loaded: (page) => page.getByRole("article").first(),
      holds: (page) => visible(page, SIMPLE_RULES),
    },
    loading: {
      path: RESULTS,
      loaded: (page) => page.locator('[aria-busy="true"]'),
      holds: async (page) => {
        await expect(
          page.locator('[aria-busy="true"] [data-slot="skeleton"]'),
        ).toHaveCount(3);
        await articles(page, 0);
      },
    },
    expired: {
      path: RESULTS,
      loaded: (page) => page.getByRole("article").first(),
      act: (page) => failNextPage(page, "Load more jobs", "Refresh results"),
      holds: (page) => failedPage(page, EXPIRED, "Refresh results"),
    },
    "page-failed": {
      path: RESULTS,
      loaded: (page) => page.getByRole("article").first(),
      act: (page) => failNextPage(page, "Load more jobs", "Retry"),
      holds: (page) => failedPage(page, "Couldn’t load more jobs", "Retry"),
    },
  },
  onboarding: {
    upload: {
      path: "/onboarding",
      loaded: (page) =>
        page.getByRole("button", { name: "Continue without a resume" }),
      holds: (page) => visible(page, "Step 1 of 3"),
    },
    review: {
      path: "/onboarding",
      loaded: (page) =>
        page.getByRole("button", { name: "Continue without a resume" }),
      act: async (page) => {
        await page.locator('input[type="file"]').setInputFiles({
          name: "resume.txt",
          mimeType: "text/plain",
          buffer: Buffer.from("Synthetic resume"),
        });
      },
      holds: async (page) => {
        await visible(page, "Step 2 of 3");
        await expect(
          page.getByRole("button", { name: "Set preferences" }),
        ).toBeVisible();
        await visible(page, /unrecognized skills/);
      },
    },
  },
  feed: {
    populated: {
      path: "/feed",
      loaded: (page) => page.getByRole("article").first(),
      holds: async (page) => {
        await articles(page, 2);
        await expect(page.getByText(FEED_DEGRADED)).toHaveCount(0);
      },
    },
    empty: {
      path: "/feed",
      loaded: heading("No more matches"),
      holds: (page) => articles(page, 0),
    },
    degraded: {
      path: "/feed",
      loaded: (page) => page.getByRole("article").first(),
      holds: (page) => visible(page, FEED_DEGRADED),
    },
    skipped: {
      path: "/feed",
      loaded: (page) => page.getByRole("article").first(),
      act: skipFirst,
      holds: async (page) => {
        await articles(page, 1);
        await expect(undoButton(page)).toBeVisible();
      },
    },
    expired: {
      path: "/feed",
      loaded: (page) => page.getByRole("article").first(),
      act: (page) => failNextPage(page, "Load more", "Refresh results"),
      holds: (page) => failedPage(page, EXPIRED, "Refresh results"),
    },
  },
  saved: {
    populated: {
      path: "/saved",
      loaded: (page) => page.getByRole("article").first(),
      holds: (page) => articles(page, 2),
    },
    empty: {
      path: "/saved",
      loaded: heading("No saved jobs yet"),
      holds: (page) => articles(page, 0),
    },
    removed: {
      path: "/saved",
      loaded: (page) => page.getByRole("article").first(),
      act: async (page) => {
        await page
          .getByRole("button", { name: "Remove" })
          .first()
          .press("Enter");
        await expect(undoButton(page)).toBeFocused();
      },
      holds: async (page) => {
        await articles(page, 1);
        await visible(page, "Removed from saved.");
        await expect(undoButton(page)).toBeVisible();
      },
    },
  },
  chat: {
    new: {
      path: "/chat",
      loaded: chatLoaded,
      holds: async (page) => {
        await expect(
          page.getByRole("list", { name: "Messages" }).getByRole("listitem"),
        ).toHaveCount(0);
        await articles(page, 0);
      },
    },
    streamed: {
      path: "/chat",
      loaded: chatLoaded,
      act: ask,
      holds: async (page) => {
        await articles(page, 2);
        await expect(
          page.getByRole("button", { name: "Stop", exact: true }),
        ).toHaveCount(0);
        await expect(page.getByText("Connection interrupted")).toHaveCount(0);
        await expect(
          page.getByRole("list", { name: "Messages" }).getByRole("link"),
        ).toHaveCount(1);
      },
    },
    compared: {
      path: "/chat",
      loaded: chatLoaded,
      act: ask,
      holds: async (page) => {
        await articles(page, 2);
        await expect(page.getByRole("columnheader")).toHaveCount(2);
      },
    },
    degraded: {
      path: "/chat",
      loaded: chatLoaded,
      act: ask,
      holds: async (page) => {
        await articles(page, 2);
        await visible(
          page,
          "Smart ranking is unavailable right now, so these jobs use simpler ranking.",
        );
      },
    },
    unavailable: {
      path: "/chat",
      loaded: chatLoaded,
      act: ask,
      holds: (page) =>
        visible(
          page,
          "Chat is unavailable right now. You can still search jobs.",
        ),
    },
    interrupted: {
      path: "/chat",
      loaded: chatLoaded,
      act: ask,
      holds: async (page) => {
        await visible(page, "Connection interrupted");
        await expect(
          page.getByRole("button", { name: "Try again" }),
        ).toBeVisible();
      },
    },
  },
  account: {
    register: {
      path: "/account",
      loaded: heading("Create an account"),
      holds: (page) => visible(page, "A forgotten password can’t be recovered"),
    },
    login: {
      path: "/account",
      loaded: heading("Create an account"),
      act: toLogin,
      holds: async (page) => {
        await visible(page, /is added to your account/);
        await visible(page, "A forgotten password can’t be recovered");
      },
    },
    refused: {
      path: "/account",
      loaded: heading("Create an account"),
      act: async (page) => {
        await toLogin(page);
        await enterDetails(page);
      },
      holds: async (page) => {
        await visible(page, "Wrong email or password.");
        await expect(field(page, "Email")).toHaveValue("asha@example.com");
      },
    },
    "signed-in": {
      path: "/account",
      loaded: heading("Create an account"),
      act: enterDetails,
      holds: async (page) => {
        await visible(page, "asha@example.com");
        await expect(
          page.getByRole("button", { name: "Log out" }),
        ).toBeVisible();
      },
    },
  },
  profile: {
    memories: {
      path: "/profile",
      loaded: profileLoaded,
      holds: async (page) => {
        await expect(deleteButton(page)).toBeVisible();
        await expect(page.getByRole("dialog")).toHaveCount(0);
      },
    },
    "no-memories": {
      path: "/profile",
      loaded: profileLoaded,
      holds: (page) => visible(page, "No memories yet"),
    },
    "delete-dialog": {
      path: "/profile",
      loaded: profileLoaded,
      act: (page) => deleteButton(page).click(),
      holds: (page) =>
        expect(
          page.getByRole("dialog", { name: "Delete this memory?" }),
        ).toBeVisible(),
    },
  },
  "/jobs": {
    "search-match": {
      path: `/jobs/1?from=${LOG_ID}`,
      loaded: jobTitle,
      holds: async (page) => {
        await expect(matchPoints(page)).toHaveCount(10);
        await expect(page.getByText(LEFT_OUT)).toHaveCount(0);
        // Markup in the description stays text.
        await visible(page, '<script>document.title = "run"</script>');
        await expect(page.locator("main img, main script")).toHaveCount(0);
        await expect(page).toHaveTitle("Job details | TopFit");
        await expect(page.locator('meta[name="robots"]')).toHaveAttribute(
          "content",
          "noindex, nofollow",
        );
      },
    },
    "profile-match": {
      path: "/jobs/1",
      loaded: jobTitle,
      holds: async (page) => {
        await expect(matchPoints(page)).toHaveCount(7);
        await visible(page, LEFT_OUT);
      },
    },
    guest: {
      path: "/jobs/1",
      loaded: jobTitle,
      holds: async (page) => {
        await expect(
          page.getByRole("link", { name: /^Create a profile to see/ }),
        ).toBeVisible();
        await expect(matchPoints(page)).toHaveCount(0);
      },
    },
    closed: {
      path: "/jobs/1",
      loaded: jobTitle,
      holds: async (page) => {
        await visible(page, "This job is closed.");
        await expect(saveButton(page)).toHaveCount(0);
        await expect(
          page.getByRole("link", { name: /^Original posting/ }),
        ).toBeVisible();
      },
    },
    "not-found": {
      path: "/jobs/1",
      loaded: heading("We can’t find this job"),
      holds: (page) =>
        expect(
          page.getByRole("main").getByRole("link", { name: "Search jobs" }),
        ).toBeVisible(),
    },
    loading: {
      path: "/jobs/1",
      loaded: (page) => page.getByText("Loading job…"),
      holds: async (page) => {
        await visible(page, "Loading job…");
        await articles(page, 0);
      },
    },
    error: {
      path: "/jobs/1",
      loaded: heading("Couldn’t load this job"),
      holds: (page) =>
        expect(page.getByRole("button", { name: "Try again" })).toBeVisible(),
    },
  },
  // Written pages. They must not need a session, so they name no API answer.
  admin: {
    numbers: {
      path: "/admin",
      loaded: heading("How TopFit is doing"),
      holds: async (page) => {
        await visible(page, "12% (6 of 50 seen)");
        await visible(page, "Not enough data yet (3 seen)");
        await expect(page.getByRole("table")).toHaveCount(3);
      },
    },
    "nothing-yet": {
      path: "/admin",
      loaded: heading("How TopFit is doing"),
      holds: (page) => visible(page, "The index is empty."),
    },
    error: {
      path: "/admin",
      loaded: heading("How TopFit is doing"),
      holds: (page) =>
        expect(page.getByRole("button", { name: "Retry" })).toBeVisible(),
    },
    stranger: {
      path: "/admin",
      loaded: heading("Page not found"),
      holds: async (page) => {
        await expect(page.getByRole("main")).not.toContainText(/admin/i);
        await expect(page.getByRole("table")).toHaveCount(0);
      },
    },
  },
  about: {
    page: {
      path: "/about",
      loaded: heading("About TopFit"),
      holds: async (page) => {
        await expect(page.getByRole("row")).toHaveCount(11);
        await footerLinks(page);
      },
    },
  },
  evals: {
    page: {
      path: "/evals",
      loaded: heading("Test results"),
      holds: async (page) => {
        await expect(page.getByRole("table")).toHaveAccessibleName(
          /newest first/,
        );
        await footerLinks(page);
      },
    },
  },
  privacy: {
    page: {
      path: "/privacy",
      loaded: (page) => page.getByRole("heading", { level: 1 }),
      holds: async (page) => {
        await expect(
          page.getByRole("main").getByRole("heading", { level: 2 }),
        ).toHaveText([
          "What we store",
          "Why",
          "Who else receives it",
          "How long we keep it",
          "How to delete it",
          "Cookies",
          "Contact",
        ]);
        await footerLinks(page);
      },
    },
  },
};

const CASES = (Object.keys(MATRIX) as Route_[]).flatMap((route) =>
  MATRIX[route].map((state) => ({
    route,
    state: state as RouteState,
    view: (STATES[route] as Record<string, State>)[state],
    first: state === MATRIX[route][0],
  })),
);
type Case = (typeof CASES)[number];

async function load(
  page: Page,
  { route, state, view }: Case,
  theme: Theme,
  problems: string[],
) {
  await page.addInitScript(
    (value) => localStorage.setItem("rk-theme", value),
    theme,
  );
  await installMocks(page, route, state, problems);
  await page.goto(view.path);
  await expect(view.loaded(page)).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
}

async function enter(page: Page, view: State) {
  await view.act?.(page);
  await view.holds(page);
  await settle(page);
}

async function open(page: Page, c: Case, theme: Theme, problems: string[]) {
  await load(page, c, theme, problems);
  await enter(page, c.view);
}

/** Wait until fonts are in and no transition is still running. */
async function settle(page: Page) {
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  await page.waitForFunction(
    () =>
      !document.querySelector("[data-starting-style], [data-ending-style]") &&
      document
        .getAnimations()
        .every(
          (a) =>
            a.playState !== "running" ||
            a.effect?.getComputedTiming().iterations === Infinity,
        ),
  );
}

async function axe(page: Page) {
  const { violations } = await new AxeBuilder({ page })
    .withTags(WCAG)
    .analyze();
  expect(
    violations.flatMap((v) =>
      v.nodes.map(
        (n) => `${v.id}: ${n.target.join(" ")} ${n.failureSummary ?? ""}`,
      ),
    ),
  ).toEqual([]);
}

async function noOverflow(page: Page) {
  const size = await page.evaluate(() => ({
    fits: document.documentElement.scrollWidth <= window.innerWidth,
    // Content can stick out of a card without widening the document, and a dialog is
    // fixed, so measure those boxes on their own.
    spilling: [
      ...document.querySelectorAll(
        'article, [data-slot="empty"], [role="dialog"]',
      ),
    ]
      .filter((el) => {
        const box = el.getBoundingClientRect();
        return (
          el.scrollWidth > el.clientWidth ||
          box.left < 0 ||
          box.right > window.innerWidth
        );
      })
      .map((el) => el.outerHTML.slice(0, 80)),
  }));
  expect(size).toEqual({ fits: true, spilling: [] });
}

test.describe("axe and overflow", () => {
  for (const c of CASES)
    for (const width of WIDTHS)
      for (const theme of THEMES)
        test(`${c.route} ${c.state} ${width} ${theme}`, async ({
          page,
          problems,
        }) => {
          await page.setViewportSize({ width, height: 800 });
          await open(page, c, theme, problems);
          await axe(page);
          await noOverflow(page);
          await c.view.holds(page);
        });
});

// 200% zoom of a 1280px window leaves 640 CSS px at two device pixels each.
test.describe("200% zoom", () => {
  test.use({ viewport: { width: 640, height: 720 }, deviceScaleFactor: 2 });
  for (const c of CASES)
    for (const theme of THEMES)
      test(`${c.route} ${c.state} ${theme}`, async ({ page, problems }) => {
        await open(page, c, theme, problems);
        await noOverflow(page);
        await c.view.holds(page);
      });
});

const DIALOG = '[role="dialog"]';

/**
 * Remember every visible, enabled control under `root` that a keyboard user must be able
 * to reach. A group with one tab stop and arrow keys counts once.
 */
function collect(page: Page, root: string) {
  return page.evaluate((selector) => {
    const scope = document.querySelector(selector)!;
    const shown = (el: HTMLElement) =>
      el.checkVisibility({ visibilityProperty: true }) &&
      !el.closest('[inert], [aria-hidden="true"]');
    const controls = [
      ...scope.querySelectorAll<HTMLElement>(
        "a[href], button, input:not([type=hidden]), select, textarea, summary, [tabindex], " +
          "[role=button], [role=link], [role=radio], [role=switch], [role=checkbox], [role=combobox]",
      ),
    ].filter((el) => {
      // A bare tabindex="-1" marks a focus target, not a control.
      if (
        el.tabIndex < 0 &&
        !el.matches(
          "a[href], button, input, select, textarea, summary, [role]:not(h1, h2, h3, article)",
        )
      )
        return false;
      if (el.matches(":disabled") || !shown(el)) return false;
      if (el.hasAttribute("data-base-ui-focus-guard")) return false;
      // Removed with Backspace or the arrow keys from the combobox input.
      if (el.matches('[data-slot="combobox-chip-remove"]')) return false;
      // The other members of a group that has one tab stop.
      const group = el.closest("[role=radiogroup], [role=group]");
      return !(
        el.tabIndex < 0 &&
        el.matches("[role=radio], [aria-pressed]") &&
        group?.querySelector('[tabindex="0"]')
      );
    });
    // Native radios with one name are one stop.
    const stops = new Map<unknown, HTMLElement[]>();
    for (const el of controls) {
      const key =
        el instanceof HTMLInputElement && el.type === "radio"
          ? `radio ${el.name}`
          : el;
      stops.set(key, [...(stops.get(key) ?? []), el]);
    }
    const w = window as unknown as { stops: HTMLElement[][] };
    w.stops = [...stops.values()];
    return {
      stops: w.stops.length,
      // Date and month inputs hold focus for one Tab per part.
      composite: controls.filter((el) =>
        el.matches("[type=date], [type=month]"),
      ).length,
    };
  }, root);
}

/** The focused element, and whether it shows a focus ring. */
async function focused(page: Page) {
  // A dialog's focus guard hands focus on a moment later. Pressing Tab before it does
  // would walk out of the dialog, which no keyboard user can do that fast.
  await page.waitForFunction(
    () => !document.activeElement?.hasAttribute("data-base-ui-focus-guard"),
  );
  return page.evaluate(async () => {
    const el = document.activeElement as HTMLElement;
    // The City combobox and input groups draw the ring on their box.
    const box = el.matches('[data-slot="combobox-chip-input"]')
      ? el.closest('[data-slot="combobox-chips"]')!
      : el.matches('[data-slot="input-group-control"]')
        ? el.closest('[data-slot="input-group"]')!
        : el;
    getComputedStyle(box).getPropertyValue("outline-width"); // starts transitions
    await Promise.all(
      box
        .getAnimations()
        .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity)
        .map((a) => a.finished.catch(() => undefined)),
    );
    const style = getComputedStyle(box);
    const outline =
      style.outlineStyle !== "none" &&
      parseFloat(style.outlineWidth) >= 2 &&
      !/(transparent|, 0\)$|\/ 0\))/.test(style.outlineColor);
    const shadow = /0px 0px 0px [2-9]px/.test(style.boxShadow);
    const w = window as unknown as {
      stops: HTMLElement[][];
      ids?: Map<Element, number>;
    };
    // Tells one element from another, listed or not.
    w.ids ??= new Map();
    const id = w.ids.get(el) ?? w.ids.size;
    w.ids.set(el, id);
    const name =
      el.getAttribute("aria-label") ??
      el.textContent?.trim() ??
      el.getAttribute("name") ??
      "";
    return {
      stop: w.stops.findIndex((members) => members.includes(el)),
      body: el === document.body,
      inDialog: !!el.closest('[role="dialog"]'),
      ringed: outline || shadow,
      composite: el.matches("[type=date], [type=month]"),
      label: `${el.tagName.toLowerCase()} ${name.slice(0, 60)}`,
      id,
    };
  });
}

/**
 * Press Tab from the focused element until focus comes back to it. Every stop must show a
 * ring, every control under `root` must be visited, and focus must not get stuck.
 */
async function walk(page: Page, root = "body") {
  const { stops, composite } = await collect(page, root);
  const start = await focused(page);
  expect(start.ringed, `no focus ring on ${start.label}`).toBe(true);
  const visited = new Set([start.stop]);
  const unringed: string[] = [];
  const cap = stops + composite * 3 + 10;
  let previous = start.id;
  let repeats = 0;
  let cycled = false;
  const trail = [start.label];
  for (let i = 0; i < cap && !cycled; i++) {
    await page.keyboard.press("Tab");
    const now = await focused(page);
    trail.push(now.label);
    repeats = now.id === previous ? repeats + 1 : 0;
    previous = now.id;
    expect(repeats, `focus is stuck on ${now.label}`).toBeLessThan(
      now.composite ? 4 : 2,
    );
    // A dialog is modal, so focus must never leave it.
    if (root === DIALOG)
      expect(now.inDialog, `focus left the dialog for ${now.label}`).toBe(true);
    if (now.id === start.id) cycled = true;
    else if (!now.body) {
      visited.add(now.stop);
      if (!now.ringed) unringed.push(now.label);
    }
  }
  expect(unringed, "stops without a focus ring").toEqual([]);
  expect(cycled, `focus did not come back:\n${trail.join("\n")}`).toBe(true);
  const missed = await page.evaluate(
    (seen) =>
      (window as unknown as { stops: HTMLElement[][] }).stops
        .filter((_, i) => !seen.includes(i))
        .map(([el]) => el.outerHTML.slice(0, 120)),
    [...visited],
  );
  expect(missed, "controls Tab never reached").toEqual([]);
}

const skipLink = (page: Page) =>
  page.getByRole("link", { name: "Skip to main content" });

test.describe("keyboard", () => {
  // The dialog state traps focus by design; it is walked in "dialogs".
  for (const c of CASES.filter((c) => c.state !== "delete-dialog"))
    for (const width of [360, 1280])
      for (const theme of THEMES)
        test(`${c.route} ${c.state} ${width} ${theme}`, async ({
          page,
          problems,
        }) => {
          await page.setViewportSize({ width, height: 800 });
          await load(page, c, theme, problems);
          const skip = skipLink(page);
          if (c.route === "search" && c.state === "initial") {
            // The search box takes focus on load, so start from the link by hand.
            await expect(page.locator("#hero-q")).toBeFocused();
            await skip.focus();
          } else {
            await page.keyboard.press("Tab");
          }
          await expect(skip).toBeFocused();
          await page.keyboard.press("Enter");
          await expect(page.locator("#main")).toBeFocused();
          await enter(page, c.view);
          await skip.focus();
          await walk(page);
        });

  for (const theme of THEMES) {
    test(`menu at 360 ${theme}`, async ({ page, problems }) => {
      await page.setViewportSize({ width: 360, height: 800 });
      await open(
        page,
        CASES.find((c) => c.route === "feed")!,
        theme,
        problems,
      );
      const menu = page.getByRole("button", { name: "Menu" });
      await menu.focus();
      await page.keyboard.press("Enter");
      await expect(
        page.getByRole("link", { name: "Profile", exact: true }),
      ).toBeVisible();
      await skipLink(page).focus();
      await walk(page);
      await menu.focus();
      await page.keyboard.press("Escape");
      await expect(
        page.getByRole("link", { name: "Profile", exact: true }),
      ).toBeHidden();
      await expect(menu).toBeFocused();
    });

    for (const [name, trigger] of [
      [
        "City filter",
        (page: Page) => page.getByRole("button", { name: "City: Bengaluru" }),
      ],
      [
        "Add filter",
        (page: Page) => page.getByRole("button", { name: "Add filter" }),
      ],
    ] as const)
      test(`${name} popover ${theme}`, async ({ page, problems }) => {
        const results = CASES.find((c) => c.state === "results")!;
        await open(page, results, theme, problems);
        await trigger(page).focus();
        await page.keyboard.press("Enter");
        const popup = page.locator('[data-slot="popover-content"]');
        await expect(popup).toBeVisible();
        await settle(page);
        await expect(popup.locator(":focus")).toHaveCount(1);
        await axe(page);
        const { stops } = await collect(page, '[data-slot="popover-content"]');
        const visited = new Set<number>();
        for (let i = 0; i <= stops; i++) {
          const now = await focused(page);
          if (now.stop < 0) break; // Tab left the popover.
          expect(now.ringed, `no focus ring on ${now.label}`).toBe(true);
          visited.add(now.stop);
          await page.keyboard.press("Tab");
        }
        expect(visited.size).toBe(stops);
        if (name === "City filter") {
          // The chip's remove button is not a Tab stop, so the keyboard needs another way.
          await trigger(page).focus();
          await page.keyboard.press("Enter");
          const chips = popup.locator('[data-slot="combobox-chip"]');
          await expect(chips).toHaveCount(1);
          await popup.getByRole("combobox", { name: "City" }).focus();
          await page.keyboard.press("Backspace");
          await expect(chips).toHaveCount(0);
        }
        await page.keyboard.press("Escape");
      });
  }
});

// The dialog closes while the request runs, so a fast and a slow reply end differently.
test.describe("undo", () => {
  for (const delay of [0, 600])
    test(`skip and undo with a ${delay} ms reply`, async ({
      page,
      problems,
    }) => {
      await page.route("**/api/interactions", async (route) => {
        await new Promise((resolve) => setTimeout(resolve, delay));
        await route.fallback();
      });
      const c = CASES.find((c) => c.state === "skipped")!;
      await load(page, c, "light", problems);
      const titles = () => page.getByRole("article").allInnerTexts();
      const before = await titles();
      await skipFirst(page);
      await settle(page);
      await expect(undoButton(page)).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(page.getByRole("article").first()).toBeFocused();
      expect(await titles()).toEqual(before);
    });
});

// With the browser's own IntersectionObserver, which the unit tests replace.
test.describe("views and opens", () => {
  for (const [route, state] of [
    ["search", "results"],
    ["feed", "populated"],
  ] as const)
    for (const refused of [false, true])
      test(`${route}, ${refused ? "refused" : "recorded"}`, async ({
        page,
        problems,
      }) => {
        await page.setViewportSize({ width: 1280, height: 1600 });
        const c = CASES.find((c) => c.route === route && c.state === state)!;
        const bodies: Record<string, unknown>[] = [];
        page.context().on("request", (request) => {
          if (request.method() === "POST" && /interactions/.test(request.url()))
            bodies.push(request.postDataJSON());
        });
        await load(page, c, "light", problems);
        // Registered last, so these win over the mocks.
        await page
          .context()
          .route("https://example.com/job", (r) => r.fulfill({ body: "ok" }));
        if (refused)
          // For any other request, this answer ends the session and empties the page.
          await page
            .context()
            .route(/\/api\/interactions/, (r) =>
              r.fulfill({ status: 403, json: { error: {} } }),
            );
        await expect
          .poll(() => bodies, { timeout: 10_000 })
          .toEqual([{ search_log_id: LOG_ID, job_ids: [1, 2] }]);
        await articles(page, 2);

        const card = page.getByRole("article").first();
        const popup = page.waitForEvent("popup");
        await card.getByRole("link", { name: /^(View posting|Open)/ }).click();
        expect((await popup).url()).toBe("https://example.com/job");
        await card.getByRole("link").first().press("Enter");
        await expect(page).toHaveURL(`/jobs/1?from=${LOG_ID}`);
        await expect(jobTitle(page)).toBeVisible();
        const open = { job_id: 1, search_log_id: LOG_ID };
        await expect
          .poll(() => bodies.slice(1))
          .toEqual([
            { ...open, action: "apply_click" },
            { ...open, action: "click" },
          ]);
        await expect(page.getByRole("main").getByRole("alert")).toHaveCount(0);
      });
});

const DIALOGS = [
  {
    name: "delete memory",
    path: "profile",
    trigger: deleteButton,
    first: "Cancel",
  },
  {
    name: "delete resume text",
    path: "profile",
    trigger: (page: Page) =>
      page.getByRole("button", { name: "Delete resume text" }),
    first: "Cancel",
  },
  {
    name: "delete all data",
    path: "profile",
    trigger: (page: Page) =>
      page.getByRole("button", { name: "Delete all my data" }),
    first: "Cancel",
  },
  {
    name: "search settings",
    path: "profile",
    trigger: (page: Page) =>
      page.getByRole("button", { name: "Search settings" }),
  },
  {
    name: "skip job",
    path: "feed",
    trigger: (page: Page) =>
      page.getByRole("button", { name: "Skip", exact: true }).first(),
  },
] as const;

test.describe("dialogs", () => {
  for (const dialog of DIALOGS)
    for (const width of [360, 1280])
      for (const theme of THEMES)
        test(`${dialog.name} ${width} ${theme}`, async ({ page, problems }) => {
          await page.setViewportSize({ width, height: 800 });
          const c = CASES.find((c) => c.route === dialog.path && c.first)!;
          await open(page, c, theme, problems);
          const trigger = dialog.trigger(page);
          await trigger.focus();
          await page.keyboard.press("Enter");
          const popup = page.getByRole("dialog");
          await expect(popup).toBeVisible();
          await settle(page);
          if ("first" in dialog)
            await expect(
              popup.getByRole("button", { name: dialog.first }),
            ).toBeFocused();
          await expect(popup.locator(":focus")).toHaveCount(1);
          await axe(page);
          await noOverflow(page);
          await walk(page, DIALOG);
          // The walk came round without leaving, so focus is still inside.
          await expect(popup.locator(":focus")).toHaveCount(1);
          await page.keyboard.press("Escape");
          await expect(popup).toHaveCount(0);
          await expect(trigger).toBeFocused();
        });
});

/** How far from its centre a click still lands on the element, pseudo-elements included. */
async function expectTarget(control: Locator) {
  await expect(control).toBeVisible();
  const size = await control.evaluate((el) => {
    el.scrollIntoView({ block: "center", inline: "center" });
    const box = el.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    const reach = (dx: number, dy: number) => {
      let n = 0;
      while (
        n < 60 &&
        el.contains(
          document.elementFromPoint(x + dx * (n + 1), y + dy * (n + 1)),
        )
      )
        n++;
      return n;
    };
    // A wide control stops counting at 121px, well past the minimum.
    return {
      width: reach(-1, 0) + reach(1, 0) + 1,
      height: reach(0, -1) + reach(0, 1) + 1,
    };
  });
  const label = await control.evaluate(
    (el) => el.getAttribute("aria-label") ?? el.textContent ?? el.tagName,
  );
  expect(size.width, `width of ${label}`).toBeGreaterThanOrEqual(44);
  expect(size.height, `height of ${label}`).toBeGreaterThanOrEqual(44);
}

test.describe("44px targets", () => {
  const targets: [string, Route_, RouteState, (page: Page) => Locator[]][] = [
    [
      "hero search and header",
      "search",
      "initial",
      (page) => [
        page.locator("#hero-q"),
        page.getByRole("button", { name: "Search jobs" }),
        page.getByRole("link", { name: "TopFit", exact: true }),
        page.getByRole("button", { name: "Search settings" }),
      ],
    ],
    [
      "search bar and filter chips",
      "search",
      "results",
      (page) => [
        page.locator("#bar-q"),
        page.getByRole("button", { name: "Search jobs" }),
        page.getByRole("button", { name: "City: Bengaluru" }),
        page.getByRole("button", { name: /suggested by/ }),
        page.getByRole("button", { name: /^Remove filter: / }).first(),
        page.getByRole("button", { name: /^Remove filter: / }).last(),
        page.getByRole("button", { name: "Add filter" }),
      ],
    ],
    [
      "Save and Skip in the feed",
      "feed",
      "populated",
      (page) => [
        page.getByRole("button", { name: "Save", exact: true }).first(),
        page.getByRole("button", { name: "Skip", exact: true }).first(),
      ],
    ],
    ["Undo in the feed", "feed", "skipped", (page) => [undoButton(page)]],
    [
      "Remove and Undo in saved jobs",
      "saved",
      "removed",
      (page) => [
        page.getByRole("button", { name: "Remove", exact: true }),
        undoButton(page),
      ],
    ],
    [
      "Delete buttons",
      "profile",
      "memories",
      (page) => [
        deleteButton(page),
        page.getByRole("button", { name: "Delete resume text" }),
        page.getByRole("button", { name: "Delete all my data" }),
      ],
    ],
    [
      "Send, Save and Skip in chat",
      "chat",
      "streamed",
      (page) => [
        page.getByRole("button", { name: "Send" }),
        page.getByRole("button", { name: "Save", exact: true }).first(),
        page.getByRole("button", { name: "Skip", exact: true }).first(),
      ],
    ],
    [
      "period buttons on /admin",
      "admin",
      "numbers",
      (page) => [
        page.getByRole("button", { name: "7 days", exact: true }),
        page.getByRole("button", { name: "28 days" }),
      ],
    ],
    [
      "Retry on /admin",
      "admin",
      "error",
      (page) => [page.getByRole("button", { name: "Retry" })],
    ],
    [
      "footer links",
      "about",
      "page",
      (page) => [
        page.getByRole("link", { name: "About", exact: true }),
        page
          .getByRole("contentinfo")
          .getByRole("link", { name: "Test results", exact: true }),
        page.getByRole("link", { name: "Privacy", exact: true }),
      ],
    ],
    [
      "links and Save on /jobs",
      "/jobs",
      "guest",
      (page) => [
        saveButton(page),
        page.getByRole("link", { name: /^View posting/ }),
        page.getByRole("link", { name: /^Greenhouse/ }),
        page.getByRole("link", { name: /^Create a profile/ }),
      ],
    ],
    [
      "card title link to /jobs",
      "feed",
      "populated",
      (page) => [page.getByRole("article").getByRole("link").first()],
    ],
  ];
  for (const width of [360, 1280]) {
    for (const [name, route, state, controls] of targets)
      test(`${name} ${width}`, async ({ page, problems }) => {
        await page.setViewportSize({ width, height: 800 });
        const c = CASES.find((c) => c.route === route && c.state === state)!;
        await open(page, c, "light", problems);
        // A disabled button takes no pointer events, so give Send something to send.
        if (route === "chat")
          await page.getByRole("textbox", { name: QUESTION }).fill("more");
        for (const control of controls(page)) await expectTarget(control);
      });

    test(`header links ${width}`, async ({ page, problems }) => {
      await page.setViewportSize({ width, height: 800 });
      await open(
        page,
        CASES.find((c) => c.route === "feed")!,
        "light",
        problems,
      );
      if (width === 360) {
        const menu = page.getByRole("button", { name: "Menu" });
        await expectTarget(menu);
        await menu.click();
      }
      const links = page
        .getByRole("navigation", { name: "Jobs" })
        .getByRole("link");
      await expect(links).toHaveCount(6);
      for (const link of await links.all()) await expectTarget(link);
    });
  }
});

test.describe("chat layout", () => {
  const streamed = CASES.find((c) => c.state === "streamed")!;
  const boxes = async (page: Page) => ({
    transcript: (await page
      .getByRole("list", { name: "Messages" })
      .boundingBox())!,
    jobs: (await page
      .getByRole("region", { name: "Jobs from this chat" })
      .boundingBox())!,
    composer: (await page.locator("form textarea").boundingBox())!,
  });

  test("two panes at 1280", async ({ page, problems }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await open(page, streamed, "light", problems);
    const { transcript, jobs } = await boxes(page);
    expect(jobs.x).toBeGreaterThan(transcript.x + transcript.width - 1);
  });

  test("stacked at 360 with the composer uncovered", async ({
    page,
    problems,
  }) => {
    await page.setViewportSize({ width: 360, height: 800 });
    await open(page, streamed, "light", problems);
    const { transcript, jobs, composer } = await boxes(page);
    expect(jobs.y).toBeGreaterThan(transcript.y);
    expect(jobs.y).toBeGreaterThan(composer.y + composer.height);
    const input = page.getByRole("textbox", { name: QUESTION });
    await input.fill("more");
    // Start with the composer out of sight, so that focusing has to bring it back.
    await page.evaluate(() => {
      (document.activeElement as HTMLElement).blur();
      window.scrollTo(0, document.body.scrollHeight);
    });
    await input.focus();
    for (const control of [input, page.getByRole("button", { name: "Send" })]) {
      await expect(control).toBeInViewport({ ratio: 1 });
      expect(
        await control.evaluate((el) => {
          const box = el.getBoundingClientRect();
          return [
            [box.left + 4, box.top + 4],
            [box.right - 4, box.bottom - 4],
            [box.left + box.width / 2, box.top + box.height / 2],
          ].every(([x, y]) => el.contains(document.elementFromPoint(x, y)));
        }),
      ).toBe(true);
    }
  });
});
