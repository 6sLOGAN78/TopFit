"use client";

import Link from "next/link";
import { CircleAlert } from "lucide-react";
import type { JobResult } from "@/lib/api";
import { resolveMarkers } from "@/lib/chat-stream";
import { Button, buttonVariants } from "@/components/ui/button";
import { DegradedNotice } from "@/components/search/degraded-notice";
import { Comparison } from "./comparison";
import type { Notice, Turn } from "./use-chat";

export const jobHeadingId = (id: number) => `job-${id}`;

/** Move focus without writing to the URL; focus also scrolls the target into view. */
export function focusById(event: React.MouseEvent, id: string) {
  event.preventDefault();
  document.getElementById(id)?.focus();
}

/** Reply text as plain text, for the one announcement when it completes. */
export function replyText(text: string, cards: ReadonlyMap<number, JobResult>) {
  return resolveMarkers(text, new Set(cards.keys()))
    .map((s) => (s.type === "text" ? s.text : cards.get(s.jobId)!.title))
    .join("");
}

export function ChatNotice({
  notice,
  alert = true,
  onRetry,
}: {
  notice: Notice;
  alert?: boolean;
  onRetry?: () => void;
}) {
  return (
    <div
      role={alert ? "alert" : undefined}
      className="flex flex-wrap items-center gap-2 rounded-xl border p-4 text-sm"
    >
      <CircleAlert aria-hidden="true" className="size-4 shrink-0" />
      <p className="min-w-0 flex-1 wrap-anywhere">{notice.text}</p>
      {notice.search ? (
        <Link
          href="/"
          className={buttonVariants({
            variant: "outline",
            className: "h-11",
          })}
        >
          Search jobs
        </Link>
      ) : null}
      {onRetry ? (
        <Button className="h-11" onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </div>
  );
}

function Reply({
  turn,
  cards,
}: {
  turn: Turn;
  cards: ReadonlyMap<number, JobResult>;
}) {
  const segments = resolveMarkers(
    turn.reply,
    new Set(cards.keys()),
    turn.state !== "done",
  );
  return (
    <p className="text-sm leading-normal wrap-anywhere whitespace-pre-wrap">
      <span className="sr-only">TopFit: </span>
      {segments.map((segment, index) =>
        segment.type === "text" ? (
          segment.text
        ) : (
          <a
            key={index}
            href={`#${jobHeadingId(segment.jobId)}`}
            onClick={(e) => focusById(e, jobHeadingId(segment.jobId))}
            className="rounded-sm font-semibold text-primary underline underline-offset-4"
          >
            {cards.get(segment.jobId)!.title}
          </a>
        ),
      )}
    </p>
  );
}

export function Transcript({
  turns,
  cards,
  closed,
  onRetry,
}: {
  turns: Turn[];
  cards: ReadonlyMap<number, JobResult>;
  closed: ReadonlySet<number>;
  onRetry: (turn: Turn) => void;
}) {
  return (
    <ol aria-label="Messages" className="flex flex-col gap-6">
      {turns.map((turn, index) => {
        const last = index === turns.length - 1;
        const compared = (turn.compared ?? []).flatMap(
          (id) => cards.get(id) ?? [],
        );
        return (
          <li key={turn.id} className="flex min-w-0 flex-col gap-3">
            <p className="max-w-full self-end rounded-xl bg-surface p-4 text-sm leading-normal wrap-anywhere whitespace-pre-wrap">
              <span className="sr-only">You: </span>
              {turn.message}
            </p>
            {turn.reply ? <Reply turn={turn} cards={cards} /> : null}
            {compared.length > 1 ? (
              <Comparison jobs={compared} closed={closed} />
            ) : null}
            {turn.noMatches ? (
              <p className="text-sm leading-normal">
                No jobs matched those filters. Try a wider location or lower
                salary.
              </p>
            ) : null}
            {turn.degraded ? <DegradedNotice on="chat" /> : null}
            {turn.notice ? (
              <ChatNotice
                notice={turn.notice}
                alert={last}
                onRetry={
                  last && turn.canRetry ? () => onRetry(turn) : undefined
                }
              />
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}
