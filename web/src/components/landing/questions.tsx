"use client";

/** Two-column layout after the FAQ block by Tailark (https://tailark.com), MIT. */
import Link from "next/link";
import type { ReactNode } from "react";
import {
  Accordion,
  AccordionItem,
  AccordionPanel,
  AccordionTrigger,
} from "@/components/vendor/accordion";
import facts from "@/content/site-facts.json";

const names = new Intl.ListFormat("en", { type: "conjunction" });
const sources = names.format(
  facts.sources
    .filter(({ key }) => !facts.blockedSources.includes(key))
    .map(({ name }) => name),
);
const LINK = "font-semibold text-foreground underline underline-offset-4";

const QUESTIONS: [string, ReactNode][] = [
  [
    "Where do the jobs come from?",
    <>
      From {sources}. We check them {facts.sourceChecksPerDay} times a day. Each
      job names its source and links to the original posting.
    </>,
  ],
  [
    "Can a company pay to be higher in the list?",
    <>
      No. The order comes from fixed rules, and{" "}
      <Link href="/about" className={LINK}>
        the weights are on the About page
      </Link>
      .
    </>,
  ],
  [
    "Do I need an account?",
    <>
      No. You can search, chat and save jobs without one. An account lets you
      use the same profile on another device.
    </>,
  ],
  [
    "What happens to my resume?",
    <>
      We send its text to an AI provider to draft your profile, then discard the
      file. We keep the text until you replace or delete it.{" "}
      <Link href="/privacy" className={LINK}>
        Read the privacy page
      </Link>
      .
    </>,
  ],
  [
    "Does search still work when the AI is down?",
    <>
      Yes. Search and ranking then run with fixed rules on our own server. Chat
      and resume reading need the AI provider.
    </>,
  ],
];

export function Questions() {
  return (
    <section
      aria-labelledby="questions-heading"
      className="grid gap-8 md:grid-cols-5 md:gap-12"
    >
      <h2
        id="questions-heading"
        className="text-3xl leading-tight font-semibold text-balance sm:text-5xl md:col-span-2"
      >
        Questions people ask first
      </h2>
      <Accordion defaultValue={[0]} className="md:col-span-3">
        {QUESTIONS.map(([question, answer], i) => (
          <AccordionItem key={question} value={i}>
            <AccordionTrigger>{question}</AccordionTrigger>
            <AccordionPanel className="text-base leading-relaxed text-muted-foreground">
              {answer}
            </AccordionPanel>
          </AccordionItem>
        ))}
      </Accordion>
    </section>
  );
}
