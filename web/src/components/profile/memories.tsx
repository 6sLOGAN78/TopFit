"use client";

// Memory text comes from chat and is untrusted: it is only ever rendered as text, never
// put in a URL, storage, a log or a query key.
import Link from "next/link";
import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
} from "@/components/ui/sheet";
import {
  deleteMemoryApiMemoryMemoryIdDelete,
  type MemoryEffectView,
  type MemoryView,
  type Preferences,
} from "@/lib/api";
import { formatSalary } from "@/lib/format";
import type { PreferenceNotes } from "./preferences";

type Field = MemoryEffectView["field"];

/** `label` names the effect on a row; `verb` completes "will no longer …". */
export const EFFECT_TEXT: Record<Field, { label: string; verb: string }> = {
  target_roles: { label: "Target role", verb: "target role" },
  cities: { label: "Preferred city", verb: "include city" },
  remote_types: {
    label: "Work arrangement",
    verb: "include work arrangement",
  },
  employment_types: {
    label: "Employment type",
    verb: "include employment type",
  },
  min_salary_inr_annual: {
    label: "Minimum salary",
    verb: "require a minimum salary of",
  },
  seniority: { label: "Seniority", verb: "include seniority" },
  include_industries: {
    label: "Prefers industry",
    verb: "prefer industry",
  },
  exclude_industries: {
    label: "Excludes industry",
    verb: "exclude industry",
  },
  avoid_company_stages: {
    label: "Avoids company stage",
    verb: "avoid company stage",
  },
  must_have_skills: { label: "Must-have skill", verb: "require skill" },
  disliked_companies: { label: "Avoids company", verb: "avoid company" },
};

function valueText({ field, value }: MemoryEffectView) {
  if (field === "min_salary_inr_annual") {
    const lpa = Number(value) / 100_000;
    return formatSalary({
      salary_min_lpa: lpa,
      salary_max_lpa: lpa,
      salary_is_estimate: false,
    }).text;
  }
  return String(value).replaceAll("_", " ");
}

const effectText = (effect: MemoryEffectView) =>
  `${EFFECT_TEXT[effect.field].label}: ${valueText(effect)}`;

const sameValue = (a: string | number, b: string | number) =>
  String(a).toLowerCase() === String(b).toLowerCase();

/** For each preference field, the values in it that a memory sets. */
export function memoryNotes(
  memories: MemoryView[],
  preferences: Preferences,
): PreferenceNotes {
  const found = new Map<Field, Set<string>>();
  for (const effect of memories.flatMap((m) => m.effects)) {
    const current = [preferences[effect.field] ?? []].flat();
    if (!current.some((v) => sameValue(v, effect.value))) continue;
    found.set(
      effect.field,
      (found.get(effect.field) ?? new Set()).add(valueText(effect)),
    );
  }
  return Object.fromEntries(
    [...found].map(([field, values]) => [
      field,
      `From your memories: ${[...values].join(", ")}`,
    ]),
  );
}

/**
 * What deleting `memory` changes. The API does not say which values the user also saved
 * themselves, so a removal is never promised outright.
 */
function consequences(
  memory: MemoryView,
  memories: MemoryView[],
  preferences: Preferences,
) {
  const others = memories
    .filter((m) => m.id !== memory.id)
    .flatMap((m) => m.effects);
  return memory.effects.map((effect) => {
    const { field, value } = effect;
    const repeated = others.some(
      (o) => o.field === field && sameValue(o.value, value),
    );
    if (repeated)
      return `${effectText(effect)} stays, because another memory also sets it.`;
    const salary = preferences.min_salary_inr_annual;
    if (field === "min_salary_inr_annual" && salary != null && salary !== value)
      return "Your minimum salary will not change, because a different amount applies now.";
    const colon = field === "min_salary_inr_annual" ? "" : ":";
    return `Your preferences will no longer ${EFFECT_TEXT[field].verb}${colon} ${valueText(effect)}, unless you also saved it yourself.`;
  });
}

const date = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium" });
const rowId = (id: number) => `delete-memory-${id}`;

export function MemoryList({
  owner,
  memories,
  preferences,
}: {
  owner: string;
  memories: MemoryView[];
  preferences: Preferences;
}) {
  const client = useQueryClient();
  const [target, setTarget] = useState<MemoryView>();
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  const sending = useRef(false);
  const cancel = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  /** The button to focus when the dialog closes; null is the heading. */
  const focusId = useRef<number | null>(null);

  function ask(memory: MemoryView) {
    focusId.current = memory.id;
    setTarget(memory);
    setFailed(false);
    setAnnouncement("");
    setOpen(true);
  }

  async function remove() {
    if (!target || sending.current) return;
    sending.current = true;
    setPending(true);
    setFailed(false);
    const { id } = target;
    try {
      const { response } = await deleteMemoryApiMemoryMemoryIdDelete({
        path: { memory_id: id },
      });
      // 404: it is already gone, which is what was asked for.
      if (!response?.ok && response?.status !== 404) throw new Error();
      const index = memories.findIndex((m) => m.id === id);
      focusId.current = memories[index + 1]?.id ?? null;
      const queryKey = ["private", "memory", owner];
      await client.cancelQueries({ queryKey });
      client.setQueryData<MemoryView[]>(queryKey, (old) =>
        old?.filter((m) => m.id !== id),
      );
      setOpen(false);
      setAnnouncement("Memory deleted.");
      for (const name of ["memory", "profile", "conversations", "jobs"])
        void client.invalidateQueries({ queryKey: ["private", name, owner] });
    } catch {
      setFailed(true);
    } finally {
      sending.current = false;
      setPending(false);
    }
  }

  const lines = target ? consequences(target, memories, preferences) : [];

  return (
    <section className="space-y-3" aria-labelledby="memories-heading">
      <h2
        ref={heading}
        id="memories-heading"
        tabIndex={-1}
        className="rounded-md font-semibold outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
      >
        What I remember
      </h2>
      <p role="status" className="sr-only">
        {announcement}
      </p>
      {memories.length === 0 ? (
        <div className="space-y-1 rounded-xl border p-4 text-sm">
          <p className="font-semibold">No memories yet</p>
          <Link
            href="/chat"
            className="flex min-h-11 items-center self-start font-semibold text-primary underline underline-offset-4"
          >
            Tell the chat what you want
          </Link>
        </div>
      ) : (
        <ul className="space-y-3">
          {memories.map((memory) => (
            <li
              key={memory.id}
              className="flex flex-wrap items-start justify-between gap-3 rounded-xl border p-4 text-sm"
            >
              <div className="min-w-0 flex-1 basis-60 space-y-1 wrap-anywhere">
                <p className="font-semibold">{memory.content}</p>
                <p>
                  {memory.effects.length
                    ? memory.effects.map(effectText).join(" · ")
                    : "Does not change your preferences"}
                </p>
                <p className="text-muted-foreground">
                  <time dateTime={memory.created_at}>
                    {date.format(new Date(memory.created_at))}
                  </time>
                </p>
              </div>
              <Button
                id={rowId(memory.id)}
                variant="outline"
                className="h-11 px-4 text-destructive"
                aria-label={`Delete memory: ${memory.content}`}
                onClick={() => ask(memory)}
              >
                Delete
              </Button>
            </li>
          ))}
        </ul>
      )}
      <Sheet
        open={open}
        onOpenChange={(next) => {
          if (!sending.current) setOpen(next);
        }}
      >
        <SheetContent
          initialFocus={cancel}
          finalFocus={() =>
            (focusId.current !== null &&
              document.getElementById(rowId(focusId.current))) ||
            heading.current
          }
          showCloseButton={false}
          className="w-full overflow-y-auto p-4"
        >
          <SheetTitle>Delete this memory?</SheetTitle>
          <SheetDescription render={<div />} className="space-y-2">
            <p className="font-semibold wrap-anywhere">{target?.content}</p>
            {lines.length ? (
              lines.map((line) => (
                <p key={line} className="wrap-anywhere">
                  {line}
                </p>
              ))
            ) : (
              <p>This memory does not change your preferences.</p>
            )}
          </SheetDescription>
          <Button
            ref={cancel}
            variant="outline"
            className="h-11 aria-disabled:opacity-50"
            disabled={pending}
            focusableWhenDisabled
            onClick={() => setOpen(false)}
          >
            Cancel
          </Button>
          <Button
            variant="destructive"
            className="h-11 aria-disabled:opacity-50"
            disabled={pending}
            focusableWhenDisabled
            onClick={() => void remove()}
          >
            {pending ? "Deleting…" : failed ? "Retry" : "Delete memory"}
          </Button>
          {failed && <p role="alert">Couldn’t delete this memory.</p>}
        </SheetContent>
      </Sheet>
    </section>
  );
}
