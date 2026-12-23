import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Check, CircleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { getProfileApiProfileGet, updateProfileApiProfilePut } from "@/lib/api";
import type { Preferences, ProfileView } from "@/lib/api/types.gen";
import { Field, levels, list, value } from "./profile-editor";

const fields = {
  target_roles: "Target roles",
  cities: "Cities",
  must_have_skills: "Must-have skills",
  include_industries: "Preferred industries",
  exclude_industries: "Excluded industries",
  disliked_companies: "Companies to avoid",
} as const;
const choices = {
  remote_types: ["Work arrangement", ["onsite", "hybrid", "remote"]],
  employment_types: [
    "Employment type",
    ["full_time", "internship", "contract", "part_time"],
  ],
  seniority: ["Seniority", levels],
  avoid_company_stages: [
    "Company stages to avoid",
    ["early", "growth", "late", "public"],
  ],
} as const;

function readPreferences(form: HTMLFormElement): Preferences {
  const data = new FormData(form);
  const salary = value(data, "salary");
  return {
    ...Object.fromEntries(Object.keys(fields).map((k) => [k, list(data, k)])),
    ...Object.fromEntries(Object.keys(choices).map((k) => [k, data.getAll(k)])),
    min_salary_inr_annual: salary ? Number(salary) : null,
  };
}

export type PreferenceNotes = Partial<Record<keyof Preferences, string>>;

export function PreferenceEditor({
  preferences,
  notes,
}: {
  preferences: Preferences;
  notes?: PreferenceNotes;
}) {
  return (
    <>
      <p className="text-sm text-muted-foreground">
        Enter up to 10 cities. Separate multiple entries with commas. Leave a
        field blank for no preference.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        {Object.entries(fields).map(([k, label]) => (
          <Field
            key={k}
            name={k}
            label={label}
            note={notes?.[k as keyof typeof fields]}
            defaultValue={preferences[k as keyof typeof fields]?.join(", ")}
          />
        ))}
      </div>
      <Field
        type="number"
        label="Minimum annual salary (INR)"
        name="salary"
        min={0}
        max={2147483647}
        step={1}
        placeholder="1000000"
        note={notes?.min_salary_inr_annual}
        defaultValue={preferences.min_salary_inr_annual ?? ""}
      />
      {Object.entries(choices).map(([k, [label, options]]) => {
        const selected: readonly string[] =
          preferences[k as keyof typeof choices] ?? [];
        return (
          <fieldset
            key={k}
            className="min-w-0 space-y-2"
            aria-describedby={
              notes?.[k as keyof typeof choices] ? `${k}-note` : undefined
            }
          >
            <legend className="text-sm font-semibold">{label}</legend>
            <div className="flex flex-wrap gap-2">
              {options.map((v) => (
                <label
                  key={v}
                  className="flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border px-3 text-sm capitalize has-checked:border-primary has-checked:bg-brand-tint"
                >
                  <input
                    className="size-4 accent-primary"
                    type="checkbox"
                    value={v}
                    name={k}
                    defaultChecked={selected.includes(v)}
                  />
                  {v.replaceAll("_", " ")}
                </label>
              ))}
            </div>
            {notes?.[k as keyof typeof choices] && (
              <p id={`${k}-note`} className="text-sm text-muted-foreground">
                {notes[k as keyof typeof choices]}
              </p>
            )}
          </fieldset>
        );
      })}
    </>
  );
}

type Key = keyof typeof fields | keyof typeof choices;
const SALARY = "min_salary_inr_annual";
const keys = [
  ...(Object.keys(fields) as Key[]),
  ...(Object.keys(choices) as Key[]),
  SALARY,
] as const;

type Values = Record<Key, string[]> & { [SALARY]: number | null };

/** Preferences as the form would read them back, so that they can be compared. */
export function toValues(preferences: Preferences): Values {
  const out = { [SALARY]: preferences[SALARY] ?? null } as Values;
  for (const k of Object.keys(fields) as (keyof typeof fields)[])
    out[k] = (preferences[k] ?? [])
      .join(",")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  for (const k of Object.keys(choices) as (keyof typeof choices)[])
    out[k] = [...(preferences[k] ?? [])];
  return out;
}

function same(a: Values[keyof Values], b: Values[keyof Values]) {
  if (!Array.isArray(a) || !Array.isArray(b)) return a === b;
  return a.length === b.length && a.every((v) => b.includes(v));
}

/** Apply what the user changed between `base` and `mine` on top of `latest`. */
function rebase(base: Values, mine: Values, latest: Values): Values {
  const out = { ...latest };
  if (mine[SALARY] !== base[SALARY]) out[SALARY] = mine[SALARY];
  for (const k of keys) {
    if (k === SALARY || same(mine[k], base[k])) continue;
    const added = mine[k].filter(
      (v) => !base[k].includes(v) && !latest[k].includes(v),
    );
    out[k] = [
      ...latest[k].filter((v) => !base[k].includes(v) || mine[k].includes(v)),
      ...added,
    ];
  }
  return out;
}

/** What to save: only the fields edited since `base`, on top of `latest`. */
export function edits(base: Values, mine: Values, latest: Values) {
  const changed = keys.filter((k) => !same(mine[k], base[k]));
  if (!changed.length) return undefined;
  const merged = rebase(base, mine, latest);
  return Object.fromEntries(changed.map((k) => [k, merged[k]])) as Preferences;
}

export function readValues(form: HTMLFormElement) {
  return toValues(readPreferences(form));
}

function write(form: HTMLFormElement, key: keyof Values, next: Values) {
  if (key === SALARY) {
    const input = form.elements.namedItem("salary") as HTMLInputElement;
    input.value = String(next[SALARY] ?? "");
  } else if (key in fields) {
    const input = form.elements.namedItem(key) as HTMLInputElement;
    input.value = next[key].join(", ");
  } else {
    for (const box of form.querySelectorAll<HTMLInputElement>(
      `input[name="${key}"]`,
    ))
      box.checked = next[key].includes(box.value);
  }
}

/**
 * The editable preferences. `preferences` includes what memories add, so a save sends only
 * the fields the user changed: an untouched field must never be written back.
 */
export function PreferenceForm({
  preferences,
  notes,
  queryKey,
  onSaved,
}: {
  preferences: Preferences;
  notes: PreferenceNotes;
  queryKey: readonly unknown[];
  onSaved: () => void;
}) {
  const client = useQueryClient();
  const form = useRef<HTMLFormElement>(null);
  const [initial] = useState(preferences);
  // The server values the form's current contents are an edit of.
  const loaded = useRef(toValues(initial));
  const saving = useRef(false);
  const [pending, setPending] = useState(false);
  const [state, setState] = useState<"" | "saved" | "failed">("");
  const kept = useRef<HTMLParagraphElement>(null);

  /** Show new server values, keeping the fields the user has edited. */
  function sync(server: Preferences) {
    const element = form.current;
    if (!element) return false;
    const base = loaded.current;
    const latest = toValues(server);
    const mine = readValues(element);
    const next = rebase(base, mine, latest);
    for (const key of keys)
      if (!same(mine[key], next[key])) write(element, key, next);
    loaded.current = latest;
    return (
      keys.some((k) => !same(base[k], latest[k])) &&
      keys.some((k) => !same(next[k], latest[k]))
    );
  }

  useEffect(() => {
    if (sync(preferences) && kept.current)
      kept.current.textContent =
        "Your preferences changed elsewhere. Your unsaved edits are kept.";
  }, [preferences]);

  async function save() {
    const element = form.current;
    if (!element || saving.current) return;
    saving.current = true;
    setPending(true);
    setState("");
    if (kept.current) kept.current.textContent = "";
    try {
      const mine = readValues(element);
      const base = loaded.current;
      // Read again: a memory may have been added or deleted since the form loaded.
      let { data } = await getProfileApiProfileGet({ throwOnError: true });
      const preferences = edits(base, mine, toValues(data.preferences ?? {}));
      if (preferences)
        ({ data } = await updateProfileApiProfilePut({
          body: { preferences },
          throwOnError: true,
        }));
      // What was submitted is saved. Only typing since then is still unsaved.
      loaded.current = mine;
      sync(data.preferences ?? {});
      await client.cancelQueries({ queryKey });
      // Never recreate an entry that account deletion removed.
      client.setQueryData<ProfileView>(queryKey, (old) => old && data);
      setState("saved");
      if (preferences) onSaved();
    } catch {
      setState("failed");
    } finally {
      saving.current = false;
      setPending(false);
    }
  }

  return (
    <form
      ref={form}
      aria-label="Preferences"
      className="space-y-4"
      onInput={() => setState("")}
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <PreferenceEditor preferences={initial} notes={notes} />
      <p
        ref={kept}
        role="status"
        className="text-sm text-muted-foreground empty:sr-only"
      />
      {state === "failed" && (
        <p role="alert" className="flex gap-2 text-sm text-destructive">
          <CircleAlert aria-hidden="true" className="size-4 shrink-0" />
          Couldn’t save your preferences. Your changes are still here.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="submit"
          className="h-11 px-4 aria-disabled:opacity-50"
          disabled={pending}
          focusableWhenDisabled
        >
          {pending
            ? "Saving…"
            : state === "failed"
              ? "Retry"
              : "Save preferences"}
        </Button>
        <p role="status" className="flex items-center gap-1 text-sm">
          {state === "saved" && (
            <Check aria-hidden="true" className="size-4 text-success" />
          )}
          {state === "saved" ? "Preferences saved" : ""}
        </p>
      </div>
    </form>
  );
}
