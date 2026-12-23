"use client";

import Link from "next/link";
import { Check, CircleAlert } from "lucide-react";
import { useState } from "react";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type InfiniteData,
} from "@tanstack/react-query";
import { guestSession } from "@/lib/session";
import {
  recommendationsApiRecommendationsGet,
  savedJobsApiSavedGet,
  type Interaction,
  type JobResult,
} from "@/lib/api";
import { createInteractionApiInteractionsPostMutation } from "@/lib/api/@tanstack/react-query.gen";
import { JobCard } from "../search/job-card";
import { DegradedNotice } from "../search/degraded-notice";
import { Button, buttonVariants } from "../ui/button";
import { SkipDialog } from "./skip-dialog";

/** A saved, skipped or removed job stays in the cached list, marked, so Undo can restore it. */
type Listed = JobResult & { gone?: boolean };

const DONE: Partial<Record<Interaction["action"], string>> = {
  save: "Job saved.",
  skip: "Job skipped.",
  unsave: "Removed from saved.",
};
const REVERSE = { save: "unsave", unsave: "save", skip: "unskip" } as const;

/** A ref that takes focus once, when its element appears. */
const focusOnMount = (el: HTMLElement | null) => el?.focus();

export function JobList({ saved = false }: { saved?: boolean }) {
  const client = useQueryClient();
  const session = useQuery({
    queryKey: ["private", "session"],
    queryFn: guestSession,
    gcTime: 0,
    retry: false,
  });
  const owner = session.data?.user.id;
  const queryKey = ["private", "jobs", owner, saved ? "saved" : "feed"];
  const jobs = useInfiniteQuery({
    queryKey,
    enabled: !!owner,
    gcTime: 0,
    initialPageParam: null as string | number | null,
    queryFn: async ({ pageParam, signal }) => {
      const common = { signal, throwOnError: true as const };
      if (saved) {
        return (
          await savedJobsApiSavedGet({
            ...common,
            query: { cursor: typeof pageParam === "number" ? pageParam : null },
          })
        ).data;
      }
      return (
        await recommendationsApiRecommendationsGet({
          ...common,
          query: { cursor: typeof pageParam === "string" ? pageParam : null },
        })
      ).data;
    },
    getNextPageParam: (last) => last.next_cursor,
    retry: false,
    // A refetch would reorder the list and drop the Undo row. New results come with the next visit.
    refetchOnReconnect: false,
  });
  const [announcement, setAnnouncement] = useState("");
  const [last, setLast] = useState<Interaction>();
  const [restored, setRestored] = useState<number>();
  const mutation = useMutation({
    ...createInteractionApiInteractionsPostMutation(),
    onSuccess: async (_, { body }) => {
      const undone =
        body.action === "unskip" || body.action === (saved ? "save" : "unsave");
      // A page still loading was started from the old list and would bring the job back.
      const loading = client.isFetching({ queryKey }) > 0;
      await client.cancelQueries({ queryKey });
      client.setQueryData<InfiniteData<{ items: Listed[] }>>(
        queryKey,
        (data) =>
          data && {
            ...data,
            pages: data.pages.map((page) => ({
              ...page,
              items: page.items.map((job) =>
                job.id === body.job_id ? { ...job, gone: !undone } : job,
              ),
            })),
          },
      );
      if (loading) void jobs.fetchNextPage();
      void client.invalidateQueries({
        queryKey: ["private", "jobs", owner, saved ? "feed" : "saved"],
      });
      setLast(undone ? undefined : body);
      setRestored(undone ? body.job_id : undefined);
      setAnnouncement(undone ? "" : (DONE[body.action] ?? ""));
    },
  });

  const seen = new Set<number>();
  const pages = jobs.data?.pages ?? [];
  const items = pages
    .flatMap((p): Listed[] => p.items)
    .filter((job) => {
      if (seen.has(job.id)) return false;
      seen.add(job.id);
      return true;
    });
  const first = pages[0];
  const missing =
    (jobs.error as { error?: { message?: string } } | null)?.error?.message ===
    "profile_required";
  const sessionFailed = session.isError || session.data === null;
  const loading = !sessionFailed && jobs.isPending;
  const failure = sessionFailed || jobs.isError;
  function submit(body: Interaction) {
    setAnnouncement("");
    mutation.mutate({ body });
  }
  return (
    <div className="mx-auto flex w-full max-w-[848px] flex-col gap-4 px-4 py-8 md:px-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-semibold">
          {saved ? "Saved jobs" : "For you"}
        </h1>
        {!saved && first ? (
          <Link
            className="flex min-h-11 items-center text-sm font-semibold text-primary underline underline-offset-4"
            href="/onboarding"
          >
            Edit profile
          </Link>
        ) : null}
      </div>
      <span className="sr-only" role="status">
        {announcement}
      </span>
      {loading ? (
        <>
          <p role="status">Finding jobs…</p>
          {[1, 2, 3].map((i) => (
            <div
              key={i}
              aria-hidden="true"
              className="h-52 rounded-xl bg-surface motion-safe:animate-pulse"
            />
          ))}
        </>
      ) : null}
      {pages.some((p) => "degraded" in p && p.degraded) ? (
        <DegradedNotice on="feed" />
      ) : null}
      {missing ? (
        <Link
          href="/onboarding"
          className={buttonVariants({ className: "h-11 self-start" })}
        >
          Create your profile
        </Link>
      ) : null}
      {items.map((job, index) => {
        const event = {
          job_id: job.id,
          position: job.position ?? index + 1,
          search_log_id:
            first && "search_log_id" in first ? first.search_log_id : null,
        };
        const retry =
          mutation.isError && mutation.variables.body.job_id === job.id ? (
            <div
              role="alert"
              className="flex flex-wrap items-center gap-2 text-sm"
            >
              Couldn’t update this job.
              <Button
                ref={focusOnMount}
                className="h-11"
                onClick={() => submit(mutation.variables.body)}
              >
                Retry
              </Button>
            </div>
          ) : null;
        if (job.gone) {
          if (last?.job_id !== job.id) return null;
          const action = REVERSE[last.action as keyof typeof REVERSE];
          return (
            <div
              key={`undo-${job.id}`}
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-2 text-sm"
            >
              <p>{DONE[last.action]}</p>
              {retry ?? (
                <Button
                  ref={focusOnMount}
                  className="h-11"
                  variant="outline"
                  disabled={mutation.isPending}
                  onClick={() => submit({ ...last, action, reason: null })}
                >
                  Undo
                </Button>
              )}
            </div>
          );
        }
        return (
          <JobCard
            key={job.id}
            ref={job.id === restored ? focusOnMount : undefined}
            job={job}
            personal
            closed={"closed" in job && job.closed === true}
            actions={
              <>
                {saved ? (
                  <>
                    <span className="flex items-center gap-1 text-sm font-semibold">
                      <Check
                        aria-hidden="true"
                        className="size-4 text-success"
                      />
                      Saved
                    </span>
                    <Button
                      className="h-11"
                      variant="outline"
                      disabled={mutation.isPending}
                      onClick={() => submit({ ...event, action: "unsave" })}
                    >
                      Remove
                    </Button>
                  </>
                ) : (
                  <>
                    <Button
                      className="h-11"
                      variant="outline"
                      disabled={mutation.isPending}
                      onClick={() => submit({ ...event, action: "save" })}
                    >
                      Save
                    </Button>
                    <SkipDialog
                      title={job.title}
                      disabled={mutation.isPending}
                      onConfirm={(reason) =>
                        submit({ ...event, action: "skip", reason })
                      }
                    />
                  </>
                )}
                {retry}
              </>
            }
          />
        );
      })}
      {failure && !missing ? (
        <div role="alert" className="space-y-3">
          <h2
            tabIndex={-1}
            className="flex items-center gap-2 text-lg font-semibold"
          >
            <CircleAlert aria-hidden="true" className="size-5 shrink-0" />
            Couldn’t load jobs
          </h2>
          <Button
            className="h-11"
            disabled={jobs.isFetching || session.isFetching}
            onClick={() =>
              sessionFailed
                ? session.refetch()
                : jobs.isFetchNextPageError
                  ? jobs.fetchNextPage()
                  : jobs.refetch()
            }
          >
            Try again
          </Button>
        </div>
      ) : null}
      {jobs.hasNextPage && !failure ? (
        <Button
          className="h-11 self-center"
          variant="outline"
          disabled={jobs.isFetching}
          onClick={() => jobs.fetchNextPage()}
        >
          {jobs.isFetchingNextPage ? "Loading…" : "Load more"}
        </Button>
      ) : null}
      {!failure &&
      !loading &&
      !jobs.hasNextPage &&
      (!saved || items.every((job) => job.gone)) ? (
        <div className="space-y-3 rounded-xl border p-6">
          <h2 tabIndex={-1} className="text-lg font-semibold">
            {saved ? "No saved jobs yet" : "No more matches"}
          </h2>
          <Link
            className={buttonVariants({
              variant: "outline",
              className: "h-11",
            })}
            href={saved ? "/feed" : "/"}
          >
            {saved ? "Browse your feed" : "Search all jobs"}
          </Link>
        </div>
      ) : null}
    </div>
  );
}
