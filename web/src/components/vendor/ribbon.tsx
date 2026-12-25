"use client";

/**
 * The bookmark from Save Button by Kokonut UI (https://kokonutui.com), @dorianbaffier, MIT.
 */
import { motion, useReducedMotion } from "motion/react";
import { useId } from "react";

const SHAPE = "M3.5 2.5a1 1 0 0 1 1-1h7a1 1 0 0 1 1 1v11.2l-4.5-3-4.5 3z";

/** A bookmark whose ink drops in from the top when `saved` turns true. */
export function Ribbon({ saved }: { saved: boolean }) {
  const clip = useId();
  const still = useReducedMotion();
  return (
    <svg
      aria-hidden="true"
      className="size-4 overflow-visible"
      fill="none"
      viewBox="0 0 16 16"
    >
      <clipPath id={clip}>
        <path d={SHAPE} />
      </clipPath>
      <g clipPath={`url(#${clip})`}>
        <motion.rect
          animate={{ y: saved ? 0 : -16 }}
          initial={false}
          transition={
            still
              ? { duration: 0 }
              : { type: "spring", stiffness: 520, damping: 24 }
          }
          className="fill-current"
          width="16"
          height="16"
        />
      </g>
      <path
        className="stroke-current"
        d={SHAPE}
        strokeLinejoin="round"
        strokeWidth="1.5"
      />
    </svg>
  );
}
