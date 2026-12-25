import { TextLink } from "@/components/info/info-page";
import facts from "@/content/site-facts.json";

export type Unit = "score" | "percent" | "count" | "ms" | "times";
export type Metric = {
  key: string;
  label: string;
  unit: string;
  value: number | null;
  of: number | null;
  low: number | null;
  high: number | null;
  target: number | null;
  lower_is_better: boolean;
  met: boolean | null;
};
export type Run = {
  suite: string;
  git_sha: string;
  date: string;
  sample: string;
  models: string[];
  source: string;
  partial: boolean;
  note: string | null;
  metrics: Metric[];
};

const day = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium",
  timeZone: "UTC",
});
export const showDate = (date: string) => day.format(new Date(date));

export function showNumber(value: number, unit: string): string {
  if (unit === "percent") return `${Math.round(value * 100)}%`;
  if (unit === "ms") return `${(value / 1000).toFixed(1)} s`;
  if (unit === "times") return `${value.toFixed(2)} times`;
  if (unit === "count") return String(value);
  return value.toFixed(2);
}

export function showValue(metric: Metric): string {
  if (metric.value === null) return "Not measured";
  const value = showNumber(metric.value, metric.unit);
  return metric.of === null ? value : `${value} of ${metric.of}`;
}

export function verdict(metric: Metric): "Met" | "Missed" | null {
  return metric.met === null ? null : metric.met ? "Met" : "Missed";
}

export function showTarget(metric: Metric): string | null {
  if (metric.target === null) return null;
  const target = showNumber(metric.target, metric.unit);
  if (metric.target === 0) return "Target 0";
  return `Target ${target} or ${metric.lower_is_better ? "less" : "more"}`;
}

export function CommitLink({ sha }: { sha: string }) {
  return (
    <TextLink href={`${facts.repositoryUrl}/commit/${sha}`}>
      <code>{sha.slice(0, 7)}</code>
    </TextLink>
  );
}

/** The latest result of one suite. The verdict is a word, never only a colour. */
export function RunResult({ run }: { run: Run }) {
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        {run.sample}, <time dateTime={run.date}>{showDate(run.date)}</time>,
        commit <CommitLink sha={run.git_sha} />
        {run.partial ? ". Partial run" : null}
      </p>
      <dl className="divide-y divide-hairline border-y border-hairline">
        {run.metrics.map((metric) => {
          const details = [
            metric.low !== null && metric.high !== null
              ? `95% interval ${showNumber(metric.low, metric.unit)} to ${showNumber(metric.high, metric.unit)}`
              : null,
            showTarget(metric),
          ].filter(Boolean);
          const word = verdict(metric);
          return (
            <div
              key={metric.key}
              className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 py-3"
            >
              <dt className="min-w-0 basis-64 grow">{metric.label}</dt>
              <dd className="tabular-nums sm:text-right">
                <strong>{showValue(metric)}</strong>
                {word ? <span className="font-semibold">, {word}</span> : null}
                {details.length ? (
                  <span className="block text-sm text-muted-foreground">
                    {details.join(". ")}
                  </span>
                ) : null}
              </dd>
            </div>
          );
        })}
      </dl>
      {run.note ? <p className="text-sm">{run.note}</p> : null}
    </div>
  );
}

/** Every published run. It scrolls inside its own box on a narrow screen. */
export function History({
  runs,
  names,
}: {
  runs: Run[];
  names: Record<string, string>;
}) {
  return (
    <div
      role="region"
      aria-label="All published test runs"
      tabIndex={0}
      className="overflow-x-auto rounded-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      <table className="w-full min-w-[560px] border-collapse text-left text-sm">
        <caption className="pb-2 text-left text-muted-foreground">
          All published runs, newest first. Each commit is the code that was
          tested.
        </caption>
        <thead>
          <tr className="border-b border-hairline-strong">
            {["Date", "Commit", "Test", "Results"].map((head) => (
              <th key={head} scope="col" className="py-2 pr-4 font-semibold">
                {head}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr
              key={`${run.suite}-${run.git_sha}`}
              className="border-b border-hairline align-top"
            >
              <td className="py-2 pr-4 whitespace-nowrap">
                <time dateTime={run.date}>{showDate(run.date)}</time>
              </td>
              <td className="py-2 pr-4">
                <CommitLink sha={run.git_sha} />
              </td>
              <th scope="row" className="py-2 pr-4 font-normal">
                {names[run.suite]}
                <span className="block text-muted-foreground">
                  {run.sample}
                  {run.partial ? ", partial run" : null}
                </span>
              </th>
              <td className="py-2">
                <ul className="space-y-1">
                  {run.metrics.map((metric) => {
                    const word = verdict(metric);
                    return (
                      <li key={metric.key}>
                        {metric.label}: {showValue(metric)}
                        {word ? `, ${word}` : null}
                      </li>
                    );
                  })}
                </ul>
                {run.note ? (
                  <p className="mt-1 text-muted-foreground">{run.note}</p>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
