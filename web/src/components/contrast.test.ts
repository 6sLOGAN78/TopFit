import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(join(process.cwd(), "src/app/globals.css"), "utf8");

function tokens(theme: "light" | "dark") {
  const start = css.indexOf(`:root[data-theme="${theme}"] {`);
  const block = css.slice(start, css.indexOf("}", start));
  return Object.fromEntries(
    [...block.matchAll(/--([a-z0-9-]+):\s*(#[0-9a-f]{6});/g)].map(
      ([, name, value]) => [name, value],
    ),
  );
}

type Rgb = number[];
const rgb = (hex: string): Rgb =>
  [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
/** `top` at `alpha` over `bottom`: what Tailwind's /opacity modifiers paint. */
const over = (top: Rgb, alpha: number, bottom: Rgb): Rgb =>
  top.map((c, i) => c * alpha + bottom[i] * (1 - alpha));

function luminance(colour: Rgb) {
  const [r, g, b] = colour.map((c) => {
    const s = c / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function ratio(a: Rgb, b: Rgb) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** "name" or "name/alpha/under": a token, optionally tinted over another token. */
function colour(all: Record<string, string>, spec: string): Rgb {
  const [name, alpha, under] = spec.split("/");
  for (const token of [name, under])
    if (token && !all[token]) throw new Error(`no token --${token}`);
  return alpha
    ? over(rgb(all[name]), Number(alpha) / 100, rgb(all[under]))
    : rgb(all[name]);
}

const PAGE = ["background", "surface"];
const TEXT: [string, string[]][] = [
  ["foreground", [...PAGE, "accent"]],
  ["muted-foreground", [...PAGE, "accent"]],
  // Links, the current header entry and reference links.
  ["primary", PAGE],
  ["primary-foreground", ["primary", "primary-pressed"]],
  // Error text, outline Delete buttons (and their hover), the destructive button.
  [
    "destructive",
    [
      ...PAGE,
      "destructive/10/background",
      "destructive/15/background",
      "destructive/10/popover",
      "destructive/15/popover",
    ],
  ],
  ["foreground", ["popover", "brand-tint"]],
  ["muted-foreground", ["popover"]],
  ["charcoal", PAGE],
  ["link", PAGE],
  ["brand-tint-foreground", ["brand-tint"]],
  ["warning", ["warning-surface"]],
  ["success", ["success-surface"]],
  // Inverted chips, pressed toggles and tooltips.
  ["background", ["foreground", "background/15/foreground"]],
  // The hero is navy in both themes.
  ["on-dark", ["navy", "on-dark/10/navy"]],
  ["on-dark-muted", ["navy"]],
  ["navy", ["on-dark", "on-dark/90/navy"]],
];
const NON_TEXT: [string, string[]][] = [
  // Focus rings, on everything they are drawn over.
  ["ring", [...PAGE, "popover"]],
  ["on-dark", ["navy"]],
  ["background", ["foreground"]],
  // Borders of inputs, selects, textareas and unchecked controls.
  ["input", [...PAGE, "popover"]],
  ["input", ["navy"]],
  // The border and native tick of a checked box, and the radio and switch fills.
  ["primary", [...PAGE, "brand-tint", "popover"]],
];
// The hero's input border sits on navy only in dark; in light the white input
// itself contrasts with navy.
const SKIP = new Set(["light input navy"]);

// The `dark:` tints in components/ui: outline and destructive buttons, and inputs.
const DARK_ONLY: [string, string[]][] = ["background", "popover"].flatMap(
  (under) => [
    [
      "destructive",
      [30, 50]
        .map((a) => `input/${a}/${under}`)
        .concat([20, 25].map((a) => `destructive/${a}/${under}`)),
    ],
    ["foreground", [`input/30/${under}`, `input/50/${under}`]],
    ["muted-foreground", [`input/30/${under}`]],
  ],
);

describe.each(["light", "dark"] as const)("%s theme", (theme) => {
  const all = tokens(theme);
  const cases = (pairs: [string, string[]][]) =>
    pairs
      .flatMap(([fg, backgrounds]) => backgrounds.map((bg) => [fg, bg]))
      .filter(([fg, bg]) => !SKIP.has(`${theme} ${fg} ${bg}`));

  it.each(cases(theme === "dark" ? [...TEXT, ...DARK_ONLY] : TEXT))(
    "text %s on %s reaches 4.5:1",
    (fg, bg) => {
      expect(ratio(colour(all, fg), colour(all, bg))).toBeGreaterThanOrEqual(
        4.5,
      );
    },
  );
  it.each(cases(NON_TEXT))("%s against %s reaches 3:1", (fg, bg) => {
    expect(ratio(colour(all, fg), colour(all, bg))).toBeGreaterThanOrEqual(3);
  });
});

it("both themes define the same colour tokens", () => {
  const light = Object.keys(tokens("light")).sort();
  expect(light.length).toBeGreaterThan(30);
  expect(Object.keys(tokens("dark")).sort()).toEqual(light);
});

it("every theme colour is mapped, and none is defined elsewhere", () => {
  for (const name of Object.keys(tokens("light")))
    expect(css).toContain(`--color-${name}: var(--${name});`);
  expect(css).not.toMatch(/\.dark\b/);
});

// Coloured paper and the brand button are the same in both themes.
describe("fixed colours", () => {
  const fixed = Object.fromEntries(
    [...css.matchAll(/--color-([a-z-]+):\s*(#[0-9a-f]{6});/g)].map(
      ([, name, value]) => [name, value],
    ),
  );
  const all = { ...tokens("light"), ...fixed, "hero-wave": "#333c68" };
  const papers = Object.keys(fixed).filter((name) => name.startsWith("tint-"));

  it("has every paper colour", () => expect(papers).toHaveLength(6));
  it.each([
    ...papers.map((paper) => ["ink", paper]),
    ["ink-muted", "paper"],
    ["paper", "brand"],
    ["paper", "brand-hover"],
    ["paper", "ink"],
    ["tint-yellow", "navy"],
    ["on-dark/80/navy", "navy"],
    // The brightest facet the hero waves draw behind text, measured from screenshots.
    ["on-dark/80/hero-wave", "hero-wave"],
  ])("text %s on %s reaches 4.5:1", (fg, bg) => {
    expect(ratio(colour(all, fg), colour(all, bg))).toBeGreaterThanOrEqual(4.5);
  });
});
