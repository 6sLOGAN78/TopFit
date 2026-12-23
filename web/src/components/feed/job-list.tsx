"use client";

import Link from "next/link";
import { Check, CircleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { guestSession } from "@/lib/session";
import {
  recommendationsApiRecommendationsGet,
  savedJobsApiSavedGet,
  type Interaction,
} from "@/lib/api";
import { createInteractionApiInteractionsPostMutation } from "@/lib/api/@tanstack/react-query.gen";
import { JobCard } from "../search/job-card";
import { DegradedNotice } from "../search/degraded-notice";
import { Button, buttonVariants } from "../ui/button";
import { SkipDialog } from "./skip-dialog";

export function JobList({ saved = false }: { saved?: boolean }) {
  const client = useQueryClient();
  const session = useQuery({
    queryKey: ["private", "session"],
    queryFn: guestSession,
    gcTime: 0,
    retry: false,
  });
  const owner = session.data?.user.id;
  const jobs = useInfiniteQuery({
    queryKey: ["private", "jobs", owner, saved ? "saved" : "feed"],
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
  });
  const [announcement, setAnnouncement] = useState("");
  const list = useRef<HTMLDivElement>(null);
  const next = useRef<number | null>(null);
  const mutation = useMutation({
    ...createInteractionApiInteractionsPostMutation(),
    onSuccess: async (_, variables) => {
      setAnnouncement(
        variables.body.action === "save" ? "Job saved." : "Job skipped.",
      );
      await client.invalidateQueries({ queryKey: ["private", "jobs", owner] });
    },
  });
  useEffect(() => {
    if (!mutation.isSuccess || next.current === null) return;
    const cards = list.current?.querySelectorAll("article");
    const target =
      cards?.[Math.min(next.current, cards.length - 1)] ??
      list.current?.querySelector("h2");
    target?.focus();
    next.current = null;
  }, [mutation.isSuccess]);

  const seen = new Set<number>();
  const pages = jobs.data?.pages ?? [];
  const items = pages
    .flatMap((p) => p.items)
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
  function submit(body: Interaction, index: number) {
    next.current = index;
    setAnnouncement("");
    mutation.mutate({ body });
  }
  return (
    <div
      ref={list}
      className="mx-auto flex w-full max-w-[848px] flex-col gap-4 px-4 py-8 md:px-6"
    >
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
        return (
          <JobCard
            key={job.id}
            job={job}
            personal
            closed={"closed" in job && job.closed === true}
            actions={
              saved ? (
                <span className="flex items-center gap-1 text-sm font-semibold">
                  <Check aria-hidden="true" className="size-4 text-success" />
                  Saved
                </span>
              ) : (
                <>
                  <Button
                    className="h-11"
                    variant="outline"
                    disabled={mutation.isPending}
                    onClick={() => submit({ ...event, action: "save" }, index)}
                  >
                    Save
                  </Button>
                  <SkipDialog
                    title={job.title}
                    disabled={mutation.isPending}
                    onConfirm={(reason) =>
                      submit({ ...event, action: "skip", reason }, index)
                    }
                  />
                  {mutation.isError &&
                  mutation.variables.body.job_id === job.id ? (
                    <div
                      role="alert"
                      className="flex flex-wrap items-center gap-2 text-sm"
                    >
                      Couldn’t update this job.
                      <Button
                        className="h-11"
                        onClick={() => submit(mutation.variables.body, index)}
                      >
                        Retry
                      </Button>
                    </div>
                  ) : null}
                </>
              )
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
      (!saved || items.length === 0) ? (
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
