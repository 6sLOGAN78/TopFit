"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { Ban, CircleAlert } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  getJobApiJobsJobIdGet,
  type JobDetail,
  type MatchBreakdown as Match,
} from "@/lib/api";
import { createInteractionApiInteractionsPostMutation } from "@/lib/api/@tanstack/react-query.gen";
import { placeText } from "@/lib/format";
import { onOpened } from "@/lib/impressions";
import { guestSession } from "@/lib/session";
import { cn } from "@/lib/utils";
import {
  isHttpUrl,
  JobSourceLine,
  JobTags,
} from "@/components/search/job-card";
import { Ribbon } from "@/components/vendor/ribbon";
import { Button, buttonVariants } from "@/components/ui/button";
import { MatchBreakdown } from "./match-breakdown";

const TEXT_LINK =
  "inline-flex min-h-11 items-center gap-1 text-sm font-semibold text-primary underline underline-offset-4";

/** A link to a listing's own site. Stored URLs are untrusted, so only http(s) links out. */
function Outside({
  url,
  className,
  children,
  ...opened
}: {
  url: string;
  className: string;
  children: ReactNode;
} & ReturnType<typeof onOpened>) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className={className}
      {...opened}
    >
      {children}
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

function SaveButton({
  jobId,
  searchLogId,
}: {
  jobId: number;
  searchLogId: string | null;
}) {
  const client = useQueryClient();
  const mutation = useMutation({
    ...createInteractionApiInteractionsPostMutation(),
    onSuccess: () =>
      client.invalidateQueries({ queryKey: ["private", "jobs"] }),
  });
  // Shown as saved at once. If the request fails, the button says Save again, with an error.
  const saved = mutation.isSuccess || mutation.isPending;
  return (
    <>
      {/* Never disabled or removed, so the keyboard keeps its place. */}
      <Button
        className="h-11 px-4 font-semibold"
        variant="outline"
        aria-disabled={saved}
        onClick={() => {
          if (saved) return;
          mutation.mutate({
            body: { job_id: jobId, action: "save", search_log_id: searchLogId },
          });
        }}
      >
        <Ribbon saved={saved} />
        {saved ? "Saved" : "Save"}
      </Button>
      <span role="status" className="sr-only">
        {mutation.isSuccess ? "Job saved." : ""}
      </span>
      {mutation.isError ? (
        <p role="alert" className="text-sm text-destructive">
          Couldn’t save this job. Try again.
        </p>
      ) : null}
    </>
  );
}

function MatchSection({ match, open }: { match: Match | null; open: boolean }) {
  // Without a stored ranking a closed job is not scored, whether or not there is a profile.
  if (!match && !open) return null;
  return (
    <section aria-labelledby="match-heading" className="flex flex-col gap-3">
      <h2 id="match-heading" className="text-base font-semibold">
        How this job fits you
      </h2>
      {match ? (
        <>
          {match.reasons?.length ? (
            <ul className="list-disc pl-4 text-sm leading-normal">
              {match.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          ) : null}
          {match.missing_skills?.length ? (
            <p className="text-sm text-muted-foreground">
              Missing skills: {match.missing_skills.join(", ")}
            </p>
          ) : null}
          {match.concerns?.length ? (
            <p className="text-sm text-warning">
              Consider: {match.concerns.join("; ")}
            </p>
          ) : null}
          <MatchBreakdown match={match} />
        </>
      ) : (
        <Link href="/onboarding" className={TEXT_LINK}>
          Create a profile to see how this job fits you
        </Link>
      )}
    </section>
  );
}

function Detail({
  detail,
  searchLogId,
}: {
  detail: JobDetail;
  searchLogId: string | null;
}) {
  const { job, match } = detail;
  const open = detail.status === "open";
  const others = detail.sources.filter((source) => source.job_id !== job.id);
  return (
    <article
      aria-labelledby="job-title"
      className="flex min-w-0 flex-col gap-6 wrap-anywhere"
    >
      {open ? null : (
        <p className="flex items-center gap-2 rounded-xl bg-warning-surface p-4 text-sm font-semibold text-warning">
          <Ban aria-hidden="true" className="size-4 shrink-0" />
          This job is closed.
        </p>
      )}
      <header className="flex flex-col gap-3">
        <h1
          id="job-title"
          className="text-3xl leading-tight font-semibold text-balance sm:text-4xl"
        >
          {job.title}
        </h1>
        <p className="text-base leading-normal text-charcoal">
          {job.company ?? "Company not stated"}, {placeText(job)}
        </p>
        <JobTags
          job={{
            ...job,
            fit_label: match?.fit_label,
            // "May be stale" adds nothing once the job is known to be closed.
            ghost_reasons: open ? job.ghost_reasons : [],
          }}
        />
        <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
          <JobSourceLine job={job} />
          <div className="flex flex-wrap items-center gap-2">
            {open ? (
              <SaveButton
                jobId={job.id}
                // The API rejects a log that is not the user's. This one is proven to be.
                searchLogId={match?.basis === "search" ? searchLogId : null}
              />
            ) : null}
            {isHttpUrl(job.url) ? (
              <Outside
                url={job.url}
                {...onOpened(job.id, searchLogId, "apply_click")}
                className={cn(
                  buttonVariants({ variant: open ? "default" : "outline" }),
                  "h-11 px-4 font-semibold",
                )}
              >
                {open ? "View posting" : "Original posting (may be gone)"}
              </Outside>
            ) : null}
          </div>
        </div>
        {others.length ? (
          <div className="flex flex-wrap items-center gap-x-4 text-sm">
            <p id="also-listed">Also listed on</p>
            <ul
              aria-labelledby="also-listed"
              className="flex flex-wrap items-center gap-x-4"
            >
              {others.map((source) => (
                <li key={source.job_id}>
                  {isHttpUrl(source.url) ? (
                    <Outside url={source.url} className={TEXT_LINK}>
                      {source.source_display_name}
                    </Outside>
                  ) : (
                    source.source_display_name
                  )}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </header>
      <MatchSection match={match} open={open} />
      <section
        aria-labelledby="description-heading"
        className="flex flex-col gap-3"
      >
        <h2 id="description-heading" className="text-base font-semibold">
          Description
        </h2>
        {detail.description_truncated ? (
          <p className="text-sm text-muted-foreground">
            {job.source_display_name} gave only an excerpt of this description.
          </p>
        ) : null}
        {/* Untrusted text: always a text node, never HTML, and URLs stay plain. */}
        <div className="text-base leading-normal wrap-anywhere whitespace-pre-line">
          {detail.description || "No description was given."}
        </div>
      </section>
    </article>
  );
}

export function JobPage({
  id,
  searchLogId,
}: {
  /** Null when the address holds no valid job ID. */
  id: number | null;
  searchLogId: string | null;
}) {
  // The match depends on whose cookie is sent, so wait for the session. Without one the
  // job itself can still be read.
  const session = useQuery({
    queryKey: ["private", "session"],
    queryFn: guestSession,
    gcTime: 0,
    retry: false,
  });
  const query = useQuery({
    queryKey: ["private", "job", session.data?.user.id, id, searchLogId],
    enabled: id !== null && !session.isPending,
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) =>
      (
        await getJobApiJobsJobIdGet({
          path: { job_id: id! },
          query: { search_log_id: searchLogId },
          signal,
          throwOnError: true,
        })
      ).data,
  });
  const code = (query.error as { error?: { code?: string } } | null)?.error
    ?.code;
  const missing = id === null || code === "not_found";
  return (
    <div className="mx-auto flex w-full max-w-[848px] flex-col gap-4 px-4 py-8 md:px-6">
      {missing ? (
        <>
          <h1 className="text-3xl leading-tight font-semibold text-balance sm:text-4xl">
            We can’t find this job
          </h1>
          <p className="text-sm leading-normal text-muted-foreground">
            It may have been removed, or the link may be wrong.
          </p>
          <Link
            href="/"
            className={buttonVariants({ className: "h-11 self-start px-4" })}
          >
            Search jobs
          </Link>
        </>
      ) : query.data ? (
        <Detail detail={query.data} searchLogId={searchLogId} />
      ) : query.isError ? (
        <div role="alert" className="space-y-3">
          <h1 className="flex items-center gap-2 text-3xl leading-tight font-semibold text-balance sm:text-4xl">
            <CircleAlert aria-hidden="true" className="size-6 shrink-0" />
            Couldn’t load this job
          </h1>
          <Button
            className="h-11 px-4"
            disabled={query.isFetching}
            onClick={() => void query.refetch()}
          >
            Try again
          </Button>
        </div>
      ) : (
        <>
          <p role="status">Loading job…</p>
          <div
            aria-hidden="true"
            className="h-96 rounded-xl bg-surface motion-safe:animate-pulse"
          />
        </>
      )}
    </div>
  );
}
