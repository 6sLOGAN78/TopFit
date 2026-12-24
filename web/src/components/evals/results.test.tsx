// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { EvalsPage } from "@/components/evals/evals-page";
import type { Metric, Run } from "@/components/evals/results";
import published from "@/content/eval-runs.json";

afterEach(cleanup);

const metric = (over: Partial<Metric>): Metric => ({
  key: over.label ?? "m",
  label: "Something",
  unit: "percent",
  value: 0.5,
  of: null,
  low: null,
  high: null,
  target: null,
  lower_is_better: false,
  met: null,
  ...over,
});
const run = (over: Partial<Run>): Run => ({
  suite: "resume",
  git_sha: "a".repeat(40),
  date: "2026-12-24",
  sample: "16 made-up resumes",
  models: ["small/model"],
  source: "docs/evals/resume.json",
  partial: false,
  note: null,
  metrics: [],
  ...over,
});
const section = (name: string) =>
  within(screen.getByRole("heading", { level: 2, name }).closest("section")!);

it("says Met, Missed and Not measured in words", () => {
  render(
    <EvalsPage
      runs={[
        run({
          metrics: [
            metric({ label: "Skills", value: 0.9, target: 0.85, met: true }),
            metric({ label: "Years", value: 0.56, target: 0.9, met: false }),
            metric({ label: "Level", value: null }),
          ],
        }),
      ]}
    />,
  );
  const values = section("Reading resumes")
    .getAllByRole("definition")
    .map((dd) => dd.textContent);
  expect(values).toEqual([
    "90% · MetTarget 85% or more",
    "56% · MissedTarget 90% or more",
    "Not measured",
  ]);
  expect(
    section("What missed its target").getByText("Resumes: Years, 56%"),
  ).toBeTruthy();
  expect(section("Chat").getByText("Not measured yet.")).toBeTruthy();
});

it("says that no person has checked the judge until one has", () => {
  const { rerender } = render(<EvalsPage runs={[]} />);
  expect(screen.getByText("Not checked against a person yet.")).toBeTruthy();
  rerender(
    <EvalsPage runs={[run({ suite: "judge", metrics: [metric({})] })]} />,
  );
  expect(screen.queryByText(/not checked against a person/i)).toBeNull();
});

it("shows a partial run as partial and only the latest run in the summary", () => {
  render(
    <EvalsPage
      runs={[
        run({ partial: true, metrics: [metric({ label: "New" })] }),
        run({
          git_sha: "b".repeat(40),
          metrics: [metric({ label: "Old", target: 1, met: false })],
        }),
      ]}
    />,
  );
  expect(section("Reading resumes").getByText(/Partial run/)).toBeTruthy();
  expect(section("Reading resumes").queryByText("Old")).toBeNull();
  expect(section("What missed its target").queryByText(/Old/)).toBeNull();
  expect(screen.getAllByRole("row")).toHaveLength(3);
});

it("shows the published runs with intervals and links to their commits", () => {
  render(<EvalsPage runs={published.runs} />);
  expect(
    screen.getByRole("table", { name: /All published runs, newest first/ }),
  ).toBeTruthy();
  expect(screen.getAllByRole("row")).toHaveLength(published.runs.length + 1);
  expect(
    section("Order of the results").getAllByText(/95% interval 0\.\d\d to/),
  ).not.toHaveLength(0);
  const first = published.runs[0]!;
  expect(
    screen
      .getAllByRole("link", { name: first.git_sha.slice(0, 7) })[0]!
      .getAttribute("href"),
  ).toBe(`https://github.com/6sLOGAN78/TopFit/commit/${first.git_sha}`);
});
