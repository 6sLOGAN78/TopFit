"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { createInteractionApiInteractionsPostMutation } from "@/lib/api/@tanstack/react-query.gen";
import type { Interaction, JobResult } from "@/lib/api";
import { SkipDialog } from "@/components/feed/skip-dialog";
import { JobCard } from "@/components/search/job-card";
import { Button } from "@/components/ui/button";
import { jobHeadingId } from "./transcript";

/** The feed's Save and Skip, for one card in a chat. */
function Actions({ job, position }: { job: JobResult; position: number }) {
  const client = useQueryClient();
  const focusCard = () =>
    document.getElementById(jobHeadingId(job.id))?.focus();
  const mutation = useMutation({
    ...createInteractionApiInteractionsPostMutation(),
    onSuccess: () =>
      client.invalidateQueries({ queryKey: ["private", "jobs"] }),
    // The buttons go at once and come back only after an error, so keep focus on their card.
    onMutate: focusCard,
  });
  const submit = (body: Interaction) => mutation.mutate({ body });
  const event = { job_id: job.id, position, search_log_id: null };
  if (mutation.isSuccess || mutation.isPending)
    return (
      <span
        // Read aloud only when the server has confirmed it.
        role={mutation.isSuccess ? "status" : undefined}
        className="flex items-center gap-1 text-sm font-semibold"
      >
        <Check aria-hidden="true" className="size-4 text-success" />
        {mutation.variables.body.action === "save"
          ? "Job saved."
          : "Job skipped."}
      </span>
    );
  return (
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
        onConfirm={(reason) => submit({ ...event, action: "skip", reason })}
      />
      {mutation.isError ? (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-sm">
          Couldn’t update this job.
          <Button
            className="h-11"
            onClick={() => submit(mutation.variables.body)}
          >
            Retry
          </Button>
        </div>
      ) : null}
    </>
  );
}

export function ChatJobs({
  cards,
  closed,
}: {
  cards: ReadonlyMap<number, JobResult>;
  closed: ReadonlySet<number>;
}) {
  return (
    <section
      aria-labelledby="chat-jobs"
      className="flex min-w-0 flex-col gap-3"
    >
      <h2
        id="chat-jobs"
        tabIndex={-1}
        className="rounded-md text-base font-semibold"
      >
        Jobs from this chat
      </h2>
      {[...cards.values()].map((job, index) => (
        <JobCard
          key={job.id}
          job={job}
          headingId={jobHeadingId(job.id)}
          personal
          closed={closed.has(job.id)}
          actions={
            closed.has(job.id) ? null : (
              <Actions job={job} position={index + 1} />
            )
          }
        />
      ))}
    </section>
  );
}
