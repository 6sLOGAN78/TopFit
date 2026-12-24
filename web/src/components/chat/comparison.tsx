import type { JobResult } from "@/lib/api";
import { formatPosted, formatSalary, placeText, regionTag } from "@/lib/format";
import { focusById, jobHeadingId } from "./transcript";

const sentence = (value: string) =>
  (value.charAt(0).toUpperCase() + value.slice(1)).replaceAll("_", " ");

const ROWS: [string, (job: JobResult) => string][] = [
  ["Company", (job) => job.company ?? "Not stated"],
  ["Location", placeText],
  ["Work mode", (job) => regionTag(job)?.text ?? "Not stated"],
  ["Salary", (job) => formatSalary(job).text],
  [
    "Level",
    (job) =>
      job.seniority === "unknown" ? "Not stated" : sentence(job.seniority),
  ],
  [
    "Type",
    (job) =>
      job.employment_type === "unknown"
        ? "Not stated"
        : sentence(job.employment_type),
  ],
  ["Skills", (job) => job.skills.slice(0, 8).join(", ") || "None listed"],
  ["Posted", (job) => formatPosted(job).replace(/^posted /, "")],
];

/** Drawn from the job records, so the model cannot get a value wrong. */
export function Comparison({
  jobs,
  closed,
}: {
  jobs: JobResult[];
  closed: ReadonlySet<number>;
}) {
  return (
    <div
      role="region"
      aria-label="Job comparison"
      tabIndex={0}
      className="overflow-x-auto rounded-xl border"
    >
      <table className="w-full text-left text-sm leading-normal">
        <caption className="sr-only">{jobs.length} jobs side by side</caption>
        <thead>
          <tr className="border-b align-top">
            <td className="p-3" />
            {jobs.map((job) => (
              <th key={job.id} scope="col" className="min-w-36 p-3">
                <a
                  href={`#${jobHeadingId(job.id)}`}
                  onClick={(e) => focusById(e, jobHeadingId(job.id))}
                  className="rounded-sm font-semibold wrap-anywhere text-primary underline underline-offset-4"
                >
                  {job.title}
                </a>
                {closed.has(job.id) ? (
                  <span className="block font-normal text-warning">Closed</span>
                ) : null}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {ROWS.map(([label, value]) => (
            <tr key={label} className="border-b align-top last:border-b-0">
              <th
                scope="row"
                className="p-3 font-normal whitespace-nowrap text-muted-foreground"
              >
                {label}
              </th>
              {jobs.map((job) => (
                <td key={job.id} className="p-3 wrap-anywhere">
                  {value(job)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
