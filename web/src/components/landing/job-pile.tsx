"use client";

import Stack from "@/components/vendor/stack";
import { cn } from "@/lib/utils";

// Real postings from the index on 25 December 2026.
const NOTICES = [
  {
    title: "Backend Software Engineer",
    company: "Enveritas",
    place: "Remote",
    pay: "₹125.1 to 143.7 LPA",
    source: "Hacker News",
    paper: "bg-tint-yellow",
  },
  {
    title: "Software Development Engineer 2, API Platform",
    company: "Sarvam AI",
    place: "Bengaluru",
    pay: null,
    source: "Ashby",
    paper: "bg-tint-sky",
  },
  {
    title: "Senior Backend Engineer (Postgres & Supabase)",
    company: "InstaSupply",
    place: "Remote",
    pay: "₹12 to 18 LPA",
    source: "Hacker News",
    paper: "bg-tint-rose",
  },
  {
    title: "Senior Software Engineer, Atlas Agent Engine",
    company: "MongoDB",
    place: "Remote",
    pay: null,
    source: "Greenhouse",
    paper: "bg-tint-mint",
  },
  {
    title: "Generative AI Engineer",
    company: "Microcom",
    place: "Remote",
    pay: "₹12 to 22 LPA",
    source: "Hacker News",
    paper: "bg-tint-peach",
  },
];

/** An unsorted heap of job notices. Drag one away to see the next. */
export function JobPile() {
  return (
    <Stack
      label="Pile of job notices. Press the right arrow key for the next one."
      layout="pile"
      visible={NOTICES.length}
      spread={0.95}
      depth={0}
      radius={12}
      tilt={12}
      sendToBackOnClick
      className="text-on-dark"
      cards={NOTICES.map((job) => (
        <div
          key={job.title}
          data-surface="paper"
          className={cn("flex h-full flex-col p-6", job.paper)}
        >
          <p className="text-2xl leading-tight font-semibold text-balance">
            {job.title}
          </p>
          <p className="mt-3 text-base">{job.company}</p>
          <dl className="mt-auto grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt>Place</dt>
            <dd className="font-semibold">{job.place}</dd>
            <dt>Pay</dt>
            <dd className="font-semibold">{job.pay ?? "Not listed"}</dd>
            <dt>Found on</dt>
            <dd className="font-semibold">{job.source}</dd>
          </dl>
        </div>
      ))}
    />
  );
}
