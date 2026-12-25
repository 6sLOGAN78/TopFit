/**
 * Stat from Dice UI (https://diceui.com), MIT.
 * Changed here: a description list without its own card, sized for a full-width band.
 */
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export function Stat({ className, ...props }: ComponentProps<"div">) {
  return (
    <div
      data-slot="stat"
      className={cn("grid grid-cols-[1fr_auto] gap-x-4 gap-y-1", className)}
      {...props}
    />
  );
}

export function StatLabel({ className, ...props }: ComponentProps<"dt">) {
  return (
    <dt
      data-slot="stat-label"
      className={cn("col-span-2 text-base", className)}
      {...props}
    />
  );
}

export function StatValue({ className, ...props }: ComponentProps<"dd">) {
  return (
    <dd
      data-slot="stat-value"
      className={cn("text-4xl font-semibold tabular-nums", className)}
      {...props}
    />
  );
}

export function StatIndicator({ className, ...props }: ComponentProps<"dd">) {
  return (
    <dd
      data-slot="stat-indicator"
      className={cn(
        "self-end rounded-sm px-2 py-1 text-sm font-semibold",
        className,
      )}
      {...props}
    />
  );
}

export function StatDescription({ className, ...props }: ComponentProps<"dd">) {
  return (
    <dd
      data-slot="stat-description"
      className={cn("col-span-2 text-sm", className)}
      {...props}
    />
  );
}
