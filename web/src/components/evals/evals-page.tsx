import type { ReactNode } from "react";
import {
  History,
  type Run,
  RunResult,
  showValue,
  verdict,
} from "@/components/evals/results";
import { InfoPage, List, Section, TextLink } from "@/components/info/info-page";
import facts from "@/content/site-facts.json";

const doc = (name: string) =>
  `${facts.repositoryUrl}/blob/main/docs/evals/${name}.md`;

const SUITES: {
  suite: string;
  title: string;
  short: string;
  about: ReactNode;
}[] = [
  {
    suite: "ranking",
    title: "Order of the results",
    short: "Ranking",
    about: (
      <>
        Do good jobs come first? An AI graded each pair of job seeker and job
        from 0 to 3. The score runs from 0 to 1, where 1 is the best possible
        order. <TextLink href={doc("ranking")}>Ranking method</TextLink>
      </>
    ),
  },
  {
    suite: "agent",
    title: "Chat",
    short: "Chat",
    about: (
      <>
        Fixed conversations run through the real chat with made-up jobs. Checks
        in code decide whether one passes. An AI judge scores the replies as
        well. <TextLink href={doc("agent")}>Chat method</TextLink>
      </>
    ),
  },
  {
    suite: "resume",
    title: "Reading resumes",
    short: "Resumes",
    about: (
      <>
        The code behind the upload page reads each resume, and we compare its
        profile with the right answers.{" "}
        <TextLink href={doc("resume")}>Resume method</TextLink>
      </>
    ),
  },
  {
    suite: "judge",
    title: "Can the AI judge be trusted?",
    short: "AI judge",
    about: (
      <>
        A person scores the same conversations without seeing the judge&apos;s
        scores. We want both within one point in at least 80% of cases.{" "}
        <TextLink href={doc("judge")}>Judge method</TextLink>
      </>
    ),
  },
];

const names = Object.fromEntries(SUITES.map((s) => [s.suite, s.short]));

export function EvalsPage({ runs }: { runs: Run[] }) {
  const latest = SUITES.map((entry) => ({
    ...entry,
    run: runs.find((run) => run.suite === entry.suite),
  }));
  const missed = latest.flatMap(({ short, run }) =>
    (run?.metrics ?? [])
      .filter((metric) => verdict(metric) === "Missed")
      .map((metric) => ({ short, metric })),
  );
  const unchecked = !latest.find(({ suite }) => suite === "judge")?.run;
  return (
    <InfoPage
      title="Test results"
      summary={
        <>
          <p>
            We test TopFit with fixed cases and show the results here, good or
            bad. Every number names the version of the code it belongs to.
          </p>
          <p>
            The tests are small, and AI wrote the cases and most of the right
            answers. Read the numbers as a rough guide, not as proof.
          </p>
        </>
      }
    >
      {latest.map(({ suite, title, about, run }) => (
        <Section key={suite} title={title}>
          <p>{about}</p>
          {run ? (
            <RunResult run={run} />
          ) : (
            <p className="font-semibold">
              {suite === "judge"
                ? "Not checked against a person yet."
                : "Not measured yet."}
            </p>
          )}
        </Section>
      ))}

      <Section title="What missed its target">
        {missed.length || unchecked ? (
          <List>
            {missed.map(({ short, metric }) => (
              <li key={`${short}-${metric.key}`}>
                {short}: {metric.label}, {showValue(metric)}
              </li>
            ))}
            {unchecked ? (
              <li>AI judge: not checked against a person yet</li>
            ) : null}
          </List>
        ) : (
          <p>Every measured target was met.</p>
        )}
      </Section>

      <Section title="How to read this">
        <List>
          <li>
            <strong>Nothing here is a real person.</strong> The job seekers,
            resumes and conversations are made up. The jobs in the ranking test
            are real postings from November 2026.
          </li>
          <li>
            <strong>AI graded the jobs</strong> and wrote the right answers for
            the resumes. No person checked them.
          </li>
          <li>
            A 95% interval shows how much a score could change with other job
            seekers. If two intervals overlap widely, the difference may be
            chance.
          </li>
          <li>
            Chat replies differ from run to run. We publish one run and do not
            repeat it for a better number.
          </li>
          <li>
            The targets were set before the tests. When we miss one, we say so
            and keep the target.
          </li>
        </List>
      </Section>

      <Section title="History">
        <History runs={runs} names={names} />
      </Section>
    </InfoPage>
  );
}
