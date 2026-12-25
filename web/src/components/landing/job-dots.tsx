"use client";

import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { useEffect, useRef, useState } from "react";
import type { DotScene } from "@/components/vendor/structure-flow";

// Counted in the index on 25 December 2026.
const TOTAL = 2421;
const FILTERS = [
  { label: "All open jobs", count: TOTAL },
  { label: "Remote and open to India", count: 209 },
  { label: "In Bengaluru", count: 168 },
  { label: "Pay is listed", count: 305 },
  { label: "Posted in the last 7 days", count: 835 },
];
const number = new Intl.NumberFormat("en-IN");

/** One dot for each open job. A filter lights up its share of the dots. */
export function JobDots() {
  const [chosen, setChosen] = useState(0);
  const section = useRef<HTMLElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const scene = useRef<DotScene | null>(null);
  const latest = useRef(0);

  useEffect(() => {
    let gone = false;
    let trigger: ScrollTrigger | undefined;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const box = section.current!;
    // Three.js is large, so it loads only when the section is near.
    const near = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        near.disconnect();
        void import("@/components/vendor/structure-flow")
          .then(({ createDotScene }) => {
            if (gone) return;
            const dots = createDotScene(canvas.current!, TOTAL);
            scene.current = dots;
            dots.show(FILTERS[latest.current].count, false);
            if (still) {
              dots.gather(1);
              return;
            }
            gsap.registerPlugin(ScrollTrigger);
            dots.gather(0);
            // Loose dots spread out into a globe as the section scrolls in.
            trigger = ScrollTrigger.create({
              trigger: box,
              start: "top 90%",
              end: "top 35%",
              scrub: true,
              onUpdate: (self) => dots.gather(self.progress),
              onRefresh: (self) => dots.gather(self.progress),
            });
          })
          // Without WebGL the counts beside the picture still say everything.
          .catch(() => undefined);
      },
      { rootMargin: "600px" },
    );
    near.observe(box);
    return () => {
      gone = true;
      near.disconnect();
      trigger?.kill();
      scene.current?.dispose();
      scene.current = null;
    };
  }, []);

  function choose(i: number) {
    setChosen(i);
    latest.current = i;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    scene.current?.show(FILTERS[i].count, !still);
  }

  return (
    <section
      ref={section}
      aria-labelledby="dots-heading"
      data-surface="navy"
      className="relative overflow-hidden bg-navy text-on-dark"
    >
      <div className="mx-auto grid w-full max-w-6xl items-center gap-x-12 px-4 py-16 sm:px-6 lg:grid-cols-[2fr_3fr] lg:py-28">
        <div className="flex flex-col gap-6">
          <h2
            id="dots-heading"
            className="text-3xl leading-tight font-semibold text-balance sm:text-5xl"
          >
            Every dot is one open job
          </h2>
          <p className="text-lg leading-relaxed text-on-dark/80">
            Pick a filter and its jobs light up. Drag the globe to spin it.
            Counted on 25 December 2026.
          </p>
          <ul className="flex flex-col border-t border-on-dark/25">
            {FILTERS.map(({ label, count }, i) => (
              <li key={label}>
                <button
                  type="button"
                  aria-pressed={i === chosen}
                  onClick={() => choose(i)}
                  className="flex min-h-12 w-full cursor-pointer items-center justify-between gap-4 border-b border-on-dark/25 text-left text-base text-on-dark/80 hover:text-on-dark aria-pressed:font-semibold aria-pressed:text-tint-yellow"
                >
                  {label}
                  <span className="tabular-nums">{number.format(count)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
        <canvas
          ref={canvas}
          aria-hidden="true"
          className="h-80 w-full cursor-grab touch-pan-y active:cursor-grabbing sm:h-[28rem] lg:absolute lg:inset-y-0 lg:right-0 lg:h-full lg:w-[58%]"
        />
      </div>
    </section>
  );
}
