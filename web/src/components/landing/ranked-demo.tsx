"use client";

import { AnimatePresence, motion, MotionConfig } from "motion/react";
import { useState } from "react";
import { AnimatedBackground } from "@/components/vendor/animated-background";
import sample from "@/content/landing-searches.json";

const captured = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "long",
  timeZone: "UTC",
}).format(new Date(sample.captured));

/** Saved results of four real searches. Jobs in both lists slide to their new place. */
export function RankedDemo() {
  const [label, setLabel] = useState(sample.searches[0].label);
  const search = sample.searches.find((s) => s.label === label)!;
  return (
    <MotionConfig reducedMotion="user">
      <section
        aria-labelledby="demo-heading"
        className="overflow-hidden rounded-2xl border border-hairline bg-card shadow-[0_24px_48px_-8px_rgb(15_15_15/20%)]"
      >
        <div className="flex flex-col gap-4 border-b border-hairline p-5 sm:p-8">
          <h2 id="demo-heading" className="text-2xl font-semibold sm:text-3xl">
            Change what you want and the order changes
          </h2>
          <div
            role="group"
            aria-label="Where you want to work"
            className="flex flex-wrap gap-1"
          >
            <AnimatedBackground
              value={label}
              className="rounded-lg bg-brand-tint"
              transition={{ type: "spring", bounce: 0.15, duration: 0.4 }}
            >
              {sample.searches.map((s) => (
                <button
                  key={s.label}
                  type="button"
                  data-id={s.label}
                  aria-pressed={s.label === label}
                  onClick={() => setLabel(s.label)}
                  className="min-h-11 cursor-pointer rounded-lg px-4 text-sm font-semibold text-muted-foreground hover:text-foreground aria-pressed:text-brand-tint-foreground"
                >
                  {s.label}
                </button>
              ))}
            </AnimatedBackground>
          </div>
          <p className="text-base">
            <span className="text-muted-foreground">Search: </span>
            {search.query}
          </p>
        </div>
        <ol className="relative divide-y divide-hairline">
          <AnimatePresence initial={false} mode="popLayout">
            {search.jobs.map((job) => (
              <motion.li
                key={job.id}
                layout="position"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0, transition: { duration: 0.1 } }}
                transition={{ type: "spring", bounce: 0.12, duration: 0.55 }}
                className="grid gap-x-6 gap-y-1 bg-card px-5 py-4 sm:grid-cols-[1fr_auto] sm:px-8"
              >
                <p className="text-base font-semibold sm:text-lg">
                  {job.title}
                </p>
                <p className="text-sm text-foreground sm:text-right">
                  {job.place}
                </p>
                <p className="text-sm text-muted-foreground">
                  {job.company}
                  {job.why ? `, ${job.why.replace("Matches", "matches")}` : ""}
                </p>
                <p className="text-sm text-muted-foreground sm:text-right">
                  {job.pay ?? "Pay not listed"}
                </p>
              </motion.li>
            ))}
          </AnimatePresence>
        </ol>
        <p className="border-t border-hairline bg-surface px-5 py-3 text-sm text-muted-foreground sm:px-8">
          The top five results on {captured}. Some of these jobs may be closed
          now.
        </p>
      </section>
    </MotionConfig>
  );
}
