import type { Preferences } from "@/lib/api/types.gen";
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

export function readPreferences(form: HTMLFormElement): Preferences {
  const data = new FormData(form);
  const salary = value(data, "salary");
  return {
    ...Object.fromEntries(Object.keys(fields).map((k) => [k, list(data, k)])),
    ...Object.fromEntries(Object.keys(choices).map((k) => [k, data.getAll(k)])),
    min_salary_inr_annual: salary ? Number(salary) : null,
  };
}

export function PreferenceEditor({
  preferences,
}: {
  preferences: Preferences;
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
        defaultValue={preferences.min_salary_inr_annual ?? ""}
      />
      {Object.entries(choices).map(([k, [label, options]]) => {
        const selected: readonly string[] =
          preferences[k as keyof typeof choices] ?? [];
        return (
          <fieldset key={k} className="min-w-0 space-y-2">
            <legend className="text-sm font-semibold">{label}</legend>
            <div className="flex flex-wrap gap-2">
              {options.map((v) => (
                <label
                  key={v}
                  className="flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border px-3 text-sm capitalize has-checked:border-brand has-checked:bg-brand-tint"
                >
                  <input
                    className="size-4 accent-brand"
                    type="checkbox"
                    value={v}
                    name={k}
                    defaultChecked={selected.includes(v)}
                  />
                  {v.replaceAll("_", " ")}
                </label>
              ))}
            </div>
          </fieldset>
        );
      })}
    </>
  );
}
