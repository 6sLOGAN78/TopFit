"use client";

/**
 * Animated Background from Motion Primitives (https://motion-primitives.com), MIT.
 * Changed here: controlled by `value`, and typed for React 19.
 */
import { AnimatePresence, motion, type Transition } from "motion/react";
import { cloneElement, useId, type ReactElement, type ReactNode } from "react";
import { cn } from "@/lib/utils";

type Item = ReactElement<{
  "data-id": string;
  className?: string;
  children?: ReactNode;
}>;

/** A highlight that slides to the item whose `data-id` is `value`. */
export function AnimatedBackground({
  children,
  value,
  className,
  transition,
}: {
  children: Item[];
  value: string;
  className?: string;
  transition?: Transition;
}) {
  const layoutId = `background-${useId()}`;
  return children.map((child) =>
    cloneElement(
      child,
      {
        key: child.props["data-id"],
        className: cn("relative", child.props.className),
      },
      <>
        <AnimatePresence initial={false}>
          {child.props["data-id"] === value ? (
            <motion.span
              aria-hidden="true"
              layoutId={layoutId}
              className={cn("absolute inset-0", className)}
              transition={transition}
            />
          ) : null}
        </AnimatePresence>
        <span className="relative">{child.props.children}</span>
      </>,
    ),
  );
}
