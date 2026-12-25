"use client";

/**
 * The panels widen like Skiper 52 "HoverExpand" by Skiper UI (https://skiper-ui.com),
 * free with attribution. Rebuilt here with buttons, so it also works by keyboard.
 */
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";

const LINK =
  "inline-flex min-h-11 items-center font-semibold underline underline-offset-4";

const WAYS: {
  title: string;
  hint: string;
  paper: string;
  body: ReactNode;
}[] = [
  {
    title: "Type it",
    hint: "One line is enough",
    paper: "bg-tint-sky",
    body: (
      <>
        <p>
          Write it the way you would tell a friend. City, pay and work mode turn
          into filters that you can see and remove.
        </p>
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">
          <dt>You type</dt>
          <dd className="font-semibold">
            backend python bengaluru 10 LPA remote ok
          </dd>
          <dt>City</dt>
          <dd className="font-semibold">Bengaluru, or remote</dd>
          <dt>Pay</dt>
          <dd className="font-semibold">₹10 LPA or more</dd>
          <dt>Skill</dt>
          <dd className="font-semibold">Python</dd>
        </dl>
      </>
    ),
  },
  {
    title: "Upload a resume",
    hint: "PDF, DOCX or TXT",
    paper: "bg-tint-peach",
    body: (
      <>
        <p>
          We read your skills, level and target roles from a PDF, DOCX or TXT
          file. You check and correct the profile before it counts.
        </p>
        <p>The file itself is thrown away after reading.</p>
        <Link href="/onboarding" className={LINK}>
          Upload a resume
        </Link>
      </>
    ),
  },
  {
    title: "Talk it through",
    hint: "Ask follow-up questions",
    paper: "bg-tint-lavender",
    body: (
      <>
        <p className="font-semibold">
          You: Backend roles in Bengaluru, Python, at least 15 LPA. No fintech
          please.
        </p>
        <p>
          TopFit: I left out Scripbox&apos;s backend role because it&apos;s a
          wealth-management company, which is fintech, and it uses Elixir and
          Ruby rather than Python.
        </p>
        <p className="text-sm">From a real chat on 25 December 2026.</p>
        <Link href="/chat" className={LINK}>
          Open the chat
        </Link>
      </>
    ),
  },
  {
    title: "Save and skip",
    hint: "It learns from both",
    paper: "bg-tint-mint",
    body: (
      <>
        <p>
          Save the jobs you like and skip the ones you don&apos;t. Both count
          towards the order of your next list, and every skip can be undone.
        </p>
        <Link href="/feed" className={LINK}>
          See jobs for you
        </Link>
      </>
    ),
  },
];

export function WaysToStart() {
  const [open, setOpen] = useState(0);
  return (
    <section aria-labelledby="ways-heading" className="flex flex-col gap-8">
      <h2
        id="ways-heading"
        className="max-w-2xl text-3xl leading-tight font-semibold text-balance sm:text-5xl"
      >
        Tell it what you want in the way that suits you
      </h2>
      <div className="flex flex-col gap-2 lg:h-[26rem] lg:flex-row">
        {WAYS.map(({ title, hint, paper, body }, i) => {
          const active = i === open;
          return (
            <div
              key={title}
              data-surface="paper"
              onPointerEnter={(e) => {
                if (
                  e.pointerType === "mouse" &&
                  window.matchMedia("(min-width: 1024px)").matches
                )
                  setOpen(i);
              }}
              className={cn(
                "flex min-w-0 flex-col overflow-hidden rounded-2xl transition-[flex-grow] duration-300 ease-in-out lg:basis-0",
                active ? "lg:grow-[4]" : "lg:grow",
                paper,
              )}
            >
              <h3 className="flex">
                <button
                  type="button"
                  aria-expanded={active}
                  aria-controls={`way-${i}`}
                  onClick={() => setOpen(i)}
                  className="min-h-16 flex-1 cursor-pointer rounded-2xl px-6 py-5 text-left text-xl font-semibold outline-offset-[-4px] lg:min-h-24 lg:text-2xl"
                >
                  {title}
                </button>
              </h3>
              {active ? null : (
                <p className="mt-auto hidden px-6 pb-6 text-base lg:block">
                  {hint}
                </p>
              )}
              <div
                id={`way-${i}`}
                hidden={!active}
                className="w-full max-w-xl space-y-5 px-6 pb-6 text-base leading-relaxed lg:mt-auto lg:w-[34rem] lg:text-lg"
              >
                {body}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
