import type { Metadata } from "next";
import type { ReactNode } from "react";
import { InfoPage, List, Section, TextLink } from "@/components/info/info-page";
import facts from "@/content/site-facts.json";

export const metadata: Metadata = {
  title: "About | TopFit",
  description: "How TopFit finds jobs and decides their order.",
};

const SIGNALS: Record<keyof typeof facts.ranking.weights, string> = {
  sem: "Similar meaning to your search or profile",
  lex: "Shared keywords",
  skill: "Your skills",
  role: "Your target roles",
  seniority: "Your level",
  location: "Your cities and remote choice",
  salary: "Your minimum salary",
  recency: "How new the job is",
  pref: "Companies, industries and stages you avoid or prefer",
  feedback: "Your saves and skips",
};

const names = new Intl.ListFormat("en", { type: "conjunction" });
const doc = (path: string) => `${facts.repositoryUrl}/blob/main/docs/${path}`;

export default function About() {
  const { ai, closing, features, ranking } = facts;
  const nameOf = (key: string) =>
    facts.sources.find((source) => source.key === key)?.name ?? key;
  const regular = facts.sources.filter(
    ({ key }) => key !== "hn" && !facts.blockedSources.includes(key),
  );
  const blocked = names.format(facts.blockedSources.map(nameOf));
  const spread = ranking.mmrLambda < 1;
  const signals = Object.entries(ranking.weights) as [
    keyof typeof SIGNALS,
    number,
  ][];
  const evidence: [string, ReactNode][] = [
    ["evals/ranking.md", "Ranking quality"],
    ["evals/ablation.md", "What each ranking step adds"],
    ["evals/diversity.md", "Similar jobs"],
    ["evals/feedback.md", "Learning from saves and skips"],
    ["evals/agent.md", "Chat"],
    ["evals/load-test.md", "Speed under load, with missed targets"],
  ];
  return (
    <InfoPage
      title="About TopFit"
      summary={
        <>
          <p>
            TopFit collects tech jobs from public sources and puts the ones that
            fit you first. You can search, upload a resume, or chat. You do not
            need an account, but with one you can use your profile on another
            device.
          </p>
          <p>
            The order comes from fixed rules with the weights shown below. There
            are no paid places. TopFit is a personal portfolio project, not a
            recruiter.
          </p>
        </>
      }
    >
      <Section title="Where the jobs come from">
        <p>
          We read jobs from {names.format(regular.map((s) => s.name))}. Each job
          names its source and links to the original posting.{" "}
          {blocked
            ? `We also try ${blocked}, but it blocks our server, so we have no jobs from there.`
            : null}
        </p>
        <p>
          We check these sources {facts.sourceChecksPerDay} times a day, so a
          new posting can take hours to reach us. After an import, it can take a
          few more minutes until search shows the new jobs.
        </p>
        <p>
          {features.hackerNews
            ? "We also read the monthly hiring thread on Hacker News once a day. An AI model picks the jobs out of the posts, so check the original before you apply."
            : "Reading the monthly hiring thread on Hacker News is built but not switched on yet."}
        </p>
      </Section>

      <Section title="How search finds jobs">
        <p>Every search runs in two ways at the same time:</p>
        <List>
          <li>
            <strong>Keywords:</strong> jobs that contain your words or skills.
          </li>
          <li>
            <strong>Meaning:</strong> jobs whose text is similar to your search,
            even with other words. A small model on our own server does this.
          </li>
        </List>
        <p>
          Each way gives up to {ranking.candidatesPerSearch} jobs. We merge the
          two lists by position, so a job that is high in both comes first. The
          best {ranking.pagePool} go on to the next step. (The method is
          reciprocal rank fusion with a constant of {ranking.rrfK}.)
        </p>
      </Section>

      <Section title="How the order is decided">
        <p>
          <strong>Without a profile,</strong> the merged list sets the order.
          New jobs get a small bonus. Jobs that look inactive lose some points.
        </p>
        <p>
          <strong>With a profile,</strong> each job gets points for these
          signals:
        </p>
        <table className="w-full border-collapse text-left">
          <caption className="sr-only">
            Ranking signals and their weights
          </caption>
          <thead>
            <tr className="border-b border-hairline-strong">
              <th scope="col" className="py-2 pr-4 font-semibold">
                Signal
              </th>
              <th scope="col" className="py-2 text-right font-semibold">
                Weight
              </th>
            </tr>
          </thead>
          <tbody>
            {signals.map(([key, weight]) => (
              <tr key={key} className="border-b border-hairline">
                <th scope="row" className="py-2 pr-4 font-normal">
                  {SIGNALS[key]}
                </th>
                <td className="py-2 text-right tabular-nums">
                  {Math.round(weight * 100)}%
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p>
          The first {ranking.companyCapTop} results hold at most{" "}
          {ranking.companyCap} jobs of one company, as long as there are enough
          other jobs.
        </p>
        {spread ? (
          <p>
            We also move very similar jobs apart. In our test this made almost
            no difference.
          </p>
        ) : null}
      </Section>

      <Section title="What saves and skips do">
        <p>
          A saved or skipped job leaves your feed, and you can undo both. With a
          profile, they also change the order: if you skip a job because of its
          level, place or skills, jobs like it move down.{" "}
          {ranking.useFeedbackVector
            ? "Jobs similar to the ones you save move up a little, and jobs similar to those you mark “not interested” move down a little. We tested this only with simulated saves, so we do not know yet how much it helps."
            : null}
        </p>
      </Section>

      <Section title="Where AI is used">
        <List>
          <li>Reading your resume, if you upload one.</li>
          <li>
            Chat: it finds, compares and saves jobs, builds a profile from what
            you say, and remembers what you tell it.
          </li>
          <li>Reading words in a search that our rules do not understand.</li>
          <li>Filling in missing details of a job, such as its level.</li>
        </List>
        <p>
          {ranking.aiRerank
            ? "An AI model also scores the first results."
            : "No chat model decides the order of your results."}{" "}
          Search still works when the AI is unavailable or our monthly AI budget
          is used up. Chat then stops. The{" "}
          <TextLink href="/privacy">privacy page</TextLink> says what we send to{" "}
          {ai.provider}.
        </p>
      </Section>

      <Section title="Closed and duplicate jobs">
        <p>
          We close a job when {closing.missedChecks} full checks of its source
          in a row no longer list it.{" "}
          {names.format(closing.recentOnlySources.map(nameOf))} show only their
          newest jobs, so we close theirs after {closing.recentOnlyDays} days,
          or when we have not seen them for {closing.recentOnlyUnseenDays} days.
          {features.hackerNews
            ? ` Jobs from Hacker News close ${closing.hackerNewsDays} days after the thread started.`
            : null}
        </p>
        <p>
          When several sources list the same job, we show it once. We match the
          company, title, level and place, so we can miss a duplicate or merge
          two different jobs.
        </p>
      </Section>

      <Section title="Known limits">
        <List>
          <li>
            <strong>AI graded the quality of our results, not people.</strong>{" "}
            The test used 35 made-up job seekers, so it is only a rough guide.
            <TextLink href="/evals">See all test results</TextLink>.
          </li>
          <li>A job can close before we notice. Check the original posting.</li>
          <li>
            Salary, level and location are read from the posting and can be
            wrong or missing.
          </li>
          <li>
            Chat can make mistakes. It can only show jobs that are in our index.
          </li>
          <li>
            Search can be slow while we import new jobs. Our load test lists the
            targets we missed.
          </li>
        </List>
      </Section>

      <Section title="Look closer">
        <p>
          The <TextLink href={facts.repositoryUrl}>code</TextLink> is public,
          and so are our <TextLink href="/evals">test results</TextLink>. The
          full reports:
        </p>
        <List>
          {evidence.map(([path, name]) => (
            <li key={path}>
              <TextLink href={doc(path)}>{name}</TextLink>
            </li>
          ))}
        </List>
      </Section>
    </InfoPage>
  );
}
