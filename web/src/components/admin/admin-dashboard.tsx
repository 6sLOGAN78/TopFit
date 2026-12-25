"use client";

import { useState, type ReactNode } from "react";
import { notFound } from "next/navigation";
import { CircleAlert } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { Section } from "@/components/info/info-page";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  getStatsApiAdminStatsGet,
  type AdminStats,
  type Launch,
  type Rate,
} from "@/lib/api";
import { formatCount } from "@/lib/format";
import { guestSession } from "@/lib/session";

type Days = 7 | 28;
const IST = "Asia/Kolkata";
// Dates without a time are already IST days, so they must not move.
const day = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});
const time = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: IST,
});
const usd = (value: number, digits = 2) => `$${value.toFixed(digits)}`;

export function rateText({ count, seen, rate }: Rate): string {
  if (rate === null) return `Not enough data yet (${formatCount(seen)} seen)`;
  return `${Math.round(rate * 100)}% (${formatCount(count)} of ${formatCount(seen)} seen)`;
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="space-y-1 py-3">
      <dt className="font-semibold">{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Facts({ children }: { children: ReactNode }) {
  return (
    <dl className="divide-y divide-hairline border-y border-hairline">
      {children}
    </dl>
  );
}

type Column = [name: string, align?: "right"];

/** The first column is the row's name. Wide tables scroll in their own box. */
function Table({
  caption,
  columns,
  rows,
}: {
  caption: string;
  columns: Column[];
  rows: { key: string; cells: ReactNode[] }[];
}) {
  const cell = (i: number) =>
    `py-2 pr-4 last:pr-0 ${columns[i][1] ? "text-right tabular-nums" : "text-left"}`;
  return (
    <div
      role="region"
      aria-label={caption}
      tabIndex={0}
      className="overflow-x-auto focus-visible:outline-2 focus-visible:outline-ring"
    >
      <table className="w-full border-collapse whitespace-nowrap">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-hairline-strong">
            {columns.map(([name], i) => (
              <th key={name} scope="col" className={`${cell(i)} font-semibold`}>
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ key, cells }) => (
            <tr key={key} className="border-b border-hairline">
              {cells.map((content, i) =>
                i === 0 ? (
                  <th key={i} scope="row" className={`${cell(i)} font-normal`}>
                    {content}
                  </th>
                ) : (
                  <td key={i} className={cell(i)}>
                    {content}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LaunchProgress({ launch }: { launch: Launch }) {
  if (!launch.first_day || !launch.last_day)
    return <p>Not started. Counting begins on the day the site is shared.</p>;
  return (
    <>
      <p>
        {day.format(new Date(launch.first_day))} to{" "}
        {day.format(new Date(launch.last_day))}. Later use does not count.
      </p>
      <Facts>
        <Fact name="Real users">
          {formatCount(launch.real_users)} of {launch.target_users}
        </Fact>
        <Fact name="Interactions">
          {formatCount(launch.interactions)} of {launch.target_interactions}
        </Fact>
      </Facts>
    </>
  );
}

/** One row per day, with the purposes it was spent on, most expensive first. */
function costRows(days: AdminStats["llm"]["days"]) {
  const byDay = Map.groupBy(days, (row) => row.day);
  return [...byDay].map(([date, rows]) => ({
    key: date,
    cells: [
      day.format(new Date(date)),
      formatCount(rows.reduce((sum, row) => sum + row.calls, 0)),
      usd(
        rows.reduce((sum, row) => sum + row.cost_usd, 0),
        3,
      ),
      rows
        .toSorted((a, b) => b.cost_usd - a.cost_usd)
        .map((row) => `${row.purpose} ${usd(row.cost_usd, 3)}`)
        .join(", "),
    ],
  }));
}

function indexRows(index: AdminStats["index"]) {
  const bySource = Map.groupBy(index, (row) => row.source);
  const jobs = (rows: AdminStats["index"], status: string) =>
    formatCount(rows.find((row) => row.status === status)?.jobs ?? 0);
  return [...bySource].map(([source, rows]) => ({
    key: source,
    cells: [
      source,
      jobs(rows, "active"),
      jobs(rows, "expired"),
      jobs(rows, "removed"),
    ],
  }));
}

function runRows(runs: AdminStats["runs"]) {
  return runs.map((run) => ({
    key: `${run.source} ${run.started_at}`,
    cells: [
      run.source,
      run.status === "failed" || run.status === "partial" ? (
        <Badge variant={run.status === "failed" ? "destructive" : "outline"}>
          {run.status === "failed" ? "Failed" : "Partly failed"}
        </Badge>
      ) : run.status === "running" ? (
        "Running"
      ) : (
        "Done"
      ),
      time.format(new Date(run.started_at)),
      run.finished_at ? time.format(new Date(run.finished_at)) : "–",
      ...[run.fetched, run.inserted, run.updated, run.expired, run.failed].map(
        formatCount,
      ),
    ],
  }));
}

function Numbers({ stats }: { stats: AdminStats }) {
  const { launch, online, llm } = stats;
  const open = stats.index
    .filter((row) => row.status === "active")
    .reduce((sum, row) => sum + row.jobs, 0);
  return (
    <>
      <Section title="Launch progress">
        <LaunchProgress launch={launch} />
      </Section>
      <Section title={`Use in the last ${stats.days} days`}>
        <Facts>
          <Fact name="Jobs opened from the top 10">
            {rateText(online.ctr_at_10)}
          </Fact>
          <Fact name="Jobs saved">{rateText(online.save_rate)}</Fact>
          <Fact name="Jobs skipped">{rateText(online.skip_rate)}</Fact>
          <Fact name="Searches per visit">
            {online.searches_per_session === null
              ? "No searches yet"
              : `${online.searches_per_session.toFixed(1)} (${formatCount(online.searches)} searches in ${formatCount(online.sessions)} visits)`}
          </Fact>
        </Facts>
        <p className="text-sm text-muted-foreground">
          Without admins and testers.
        </p>
      </Section>
      <Section title="AI cost">
        <p>
          This month: {usd(llm.month_usd)} of {usd(llm.month_limit_usd)}
        </p>
        {llm.days.length ? (
          <>
            <Table
              caption="AI cost per day"
              columns={[
                ["Day"],
                ["Calls", "right"],
                ["Cost", "right"],
                ["For"],
              ]}
              rows={costRows(llm.days)}
            />
            <p className="text-sm text-muted-foreground">
              Days leave out people who deleted their data. The month includes
              them.
            </p>
          </>
        ) : (
          <p>No AI calls in the last {stats.days} days.</p>
        )}
      </Section>
      <Section title="Job index">
        {stats.index.length ? (
          <>
            <p>{formatCount(open)} open jobs</p>
            <Table
              caption="Jobs by source"
              columns={[
                ["Source"],
                ["Open", "right"],
                ["Expired", "right"],
                ["Removed", "right"],
              ]}
              rows={indexRows(stats.index)}
            />
          </>
        ) : (
          <p>The index is empty.</p>
        )}
      </Section>
      <Section title="Last 20 imports">
        {stats.runs.length ? (
          <Table
            caption="Last 20 imports, times in IST"
            columns={[
              ["Source"],
              ["Result"],
              ["Started (IST)"],
              ["Finished (IST)"],
              ["Read", "right"],
              ["New", "right"],
              ["Changed", "right"],
              ["Expired", "right"],
              ["Errors", "right"],
            ]}
            rows={runRows(stats.runs)}
          />
        ) : (
          <p>No imports yet.</p>
        )}
      </Section>
    </>
  );
}

export function AdminDashboard() {
  const [days, setDays] = useState<Days>(7);
  const session = useQuery({
    queryKey: ["private", "session"],
    queryFn: guestSession,
    gcTime: 0,
    retry: false,
  });
  const query = useQuery({
    queryKey: ["private", "admin", session.data?.user.id, days],
    enabled: !session.isPending,
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const { data, error, response } = await getStatsApiAdminStatsGet({
        query: { days },
        signal,
      });
      if (response?.status === 404) return null;
      if (!data) throw error;
      return data;
    },
  });
  if (query.data === null) notFound();
  if (query.isPending)
    return (
      <div className="mx-auto w-full max-w-3xl space-y-4 px-4 py-8">
        <p role="status" className="sr-only">
          Loading…
        </p>
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  return (
    <div className="mx-auto w-full max-w-3xl space-y-10 px-4 py-8 leading-relaxed">
      <header className="space-y-4">
        <h1 className="text-3xl leading-tight font-semibold text-balance sm:text-4xl">
          How TopFit is doing
        </h1>
        <div role="group" aria-label="Period" className="flex gap-2">
          {([7, 28] as const).map((value) => (
            <Button
              key={value}
              variant={value === days ? "default" : "outline"}
              aria-pressed={value === days}
              className="min-h-11 px-4"
              onClick={() => setDays(value)}
            >
              {value} days
            </Button>
          ))}
        </div>
      </header>
      {query.isError ? (
        <Alert variant="destructive">
          <CircleAlert aria-hidden="true" />
          <AlertTitle>Couldn’t load the numbers</AlertTitle>
          <AlertDescription>
            Check your connection and try again.
          </AlertDescription>
          <Button
            variant="outline"
            className="col-start-2 mt-2 min-h-11 w-fit px-4"
            onClick={() => void query.refetch()}
          >
            Retry
          </Button>
        </Alert>
      ) : (
        <Numbers stats={query.data} />
      )}
    </div>
  );
}
