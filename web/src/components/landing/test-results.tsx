import Link from "next/link";
import {
  showDate,
  showTarget,
  showValue,
  verdict,
  type Run,
} from "@/components/evals/results";
import {
  Stat,
  StatDescription,
  StatIndicator,
  StatLabel,
  StatValue,
} from "@/components/vendor/stat";
import published from "@/content/eval-runs.json";

const runs = published.runs as Run[];

// Two that passed and two that did not. The numbers come from the published runs.
const SHOWN = [
  ["agent", "ungrounded_delivered", "Jobs the chat made up"],
  ["ranking", "recall_at_50", "Good jobs found in the first 50 results"],
  ["ranking", "ndcg_vs_lexical", "Ranking compared with plain keyword search"],
  [
    "agent",
    "first_token_p95_ms",
    "Wait for the first word of a slow chat reply",
  ],
] as const;

/** Test results on a yellow band, with the missed targets left in. */
export function TestResults() {
  const latest = runs.find((run) => run.suite === "ranking");
  return (
    <section
      aria-labelledby="results-heading"
      data-surface="paper"
      className="bg-tint-yellow"
    >
      <div className="mx-auto grid w-full max-w-6xl gap-12 px-4 py-16 sm:px-6 lg:grid-cols-[2fr_3fr] lg:py-24">
        <div className="flex flex-col gap-4">
          <h2
            id="results-heading"
            className="text-3xl leading-tight font-semibold text-balance sm:text-5xl"
          >
            We also publish the tests we fail
          </h2>
          <p className="text-lg leading-relaxed">
            Every target was set before the test. The job seekers and chats are
            made up, the jobs are real, and AI did most of the grading, so read
            these as a rough guide.
            {latest ? ` Measured on ${showDate(latest.date)}.` : null}
          </p>
          <Link
            href="/evals"
            className="inline-flex min-h-11 items-center self-start font-semibold underline underline-offset-4"
          >
            Read all test results
          </Link>
        </div>
        <dl className="grid content-start gap-x-12 gap-y-10 sm:grid-cols-2">
          {SHOWN.map(([suite, key, label]) => {
            const metric = runs
              .find((run) => run.suite === suite)
              ?.metrics.find((m) => m.key === key);
            if (!metric) return null;
            const result = verdict(metric);
            return (
              <Stat key={key} className="border-t border-ink pt-4">
                <StatLabel>{label}</StatLabel>
                <StatValue>{showValue(metric)}</StatValue>
                {result ? (
                  <StatIndicator
                    className={
                      result === "Met"
                        ? "border border-ink"
                        : "bg-ink text-paper"
                    }
                  >
                    {result}
                  </StatIndicator>
                ) : null}
                <StatDescription>{showTarget(metric)}</StatDescription>
              </Stat>
            );
          })}
        </dl>
      </div>
    </section>
  );
}
