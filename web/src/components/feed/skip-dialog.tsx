import { useState } from "react";
import type { SkipReason } from "@/lib/api";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetTrigger,
  SheetContent,
  SheetTitle,
  SheetClose,
} from "@/components/ui/sheet";

const reasons: [SkipReason, string][] = [
  ["too_senior", "Too senior"],
  ["wrong_location", "Wrong location"],
  ["wrong_stack", "Wrong stack"],
  ["job_closed", "Job closed"],
  ["not_interested", "Not interested"],
];

export function SkipDialog({
  title,
  disabled,
  onConfirm,
}: {
  title: string;
  disabled: boolean;
  onConfirm: (reason: SkipReason) => void;
}) {
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useState<SkipReason>();
  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        setChoice(undefined);
      }}
    >
      <SheetTrigger
        render={
          <Button variant="outline" className="h-11" disabled={disabled} />
        }
      >
        Skip
      </SheetTrigger>
      <SheetContent
        side="bottom"
        showCloseButton={false}
        className="mx-auto max-h-[95dvh] max-w-lg overflow-y-auto rounded-t-xl p-6 motion-reduce:transition-none"
      >
        <SheetTitle className="text-base font-semibold wrap-anywhere">
          Skip {title}?
        </SheetTitle>
        <fieldset>
          <legend className="mb-2 text-muted-foreground">
            Why isn’t this job a match?
          </legend>
          {reasons.map(([value, label]) => (
            <label
              key={value}
              className="flex min-h-11 cursor-pointer items-center gap-3"
            >
              <input
                type="radio"
                name="reason"
                checked={choice === value}
                value={value}
                onChange={() => setChoice(value)}
                className="size-4 accent-primary focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
              />
              {label}
            </label>
          ))}
        </fieldset>
        <div className="flex justify-end gap-2">
          <SheetClose render={<Button variant="outline" className="h-11" />}>
            Cancel
          </SheetClose>
          <Button
            className="h-11"
            disabled={!choice || disabled}
            onClick={() => {
              if (choice) {
                setOpen(false);
                onConfirm(choice);
              }
            }}
          >
            Skip job
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
