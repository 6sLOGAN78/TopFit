import { useId, useState, type ComponentProps } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type {
  CandidateProfile,
  Education,
  Experience,
} from "@/lib/api/types.gen";

export const levels = ["intern", "junior", "mid", "senior", "lead"] as const;
export function Field({
  label,
  note,
  ...props
}: ComponentProps<"input"> & { label: string; note?: string }) {
  const id = useId();
  const [error, setError] = useState("");
  return (
    <div className="min-w-0 space-y-1">
      <label className="text-sm font-semibold" htmlFor={id}>
        {label}
      </label>
      <Input
        id={id}
        className="h-11 bg-background md:text-base"
        maxLength={4000}
        {...props}
        aria-describedby={
          [note && id + "-note", error && id + "-error"]
            .filter(Boolean)
            .join(" ") || undefined
        }
        aria-invalid={!!error}
        onInvalid={(e) => setError(e.currentTarget.validationMessage)}
        onInput={() => setError("")}
      />
      {note && (
        <p
          id={id + "-note"}
          className="text-sm text-muted-foreground wrap-anywhere"
        >
          {note}
        </p>
      )}
      {error && (
        <p id={id + "-error"} className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

export function value(data: FormData, key: string) {
  return String(data.get(key) ?? "").trim();
}
export function list(data: FormData, key: string, delimiter = ",") {
  return value(data, key)
    .split(delimiter)
    .map((s) => s.trim())
    .filter(Boolean);
}
export function readProfile(form: HTMLFormElement): CandidateProfile {
  const data = new FormData(form);
  const experience = data.getAll("role").map((_, i) => {
    const key = "role" + i;
    return {
      title: value(data, key + "title"),
      company: value(data, key + "company"),
      start: value(data, key + "start") || null,
      end: value(data, key + "end") || null,
      skills_used: list(data, key + "skills"),
      highlights: list(data, key + "highlights", "\n"),
    };
  });
  const education = data.getAll("study").map((_, i) => {
    const key = "study" + i;
    return {
      institution: value(data, key + "institution"),
      degree: value(data, key + "degree") || null,
      field: value(data, key + "field") || null,
      graduation_year: Number(value(data, key + "year")) || null,
    };
  });
  return {
    full_name: value(data, "name") || null,
    headline: value(data, "headline") || null,
    location: value(data, "location") || null,
    years_experience: Number(value(data, "years")),
    seniority: value(data, "seniority") as CandidateProfile["seniority"],
    skills: list(data, "skills"),
    primary_roles: list(data, "roles"),
    projects: list(data, "projects", "\n"),
    experience,
    education,
  };
}

function Lines({
  label,
  name,
  items,
}: {
  label: string;
  name: string;
  items?: string[];
}) {
  return (
    <label className="grid gap-1 text-sm font-semibold">
      {label}
      <textarea
        className="min-h-24 rounded-lg border bg-background p-2 text-base font-normal focus-visible:ring-2 focus-visible:ring-brand"
        name={name}
        defaultValue={items?.join("\n")}
        placeholder="One per line"
        maxLength={4000}
      />
    </label>
  );
}

export function ProfileEditor({
  profile,
  unmapped,
}: {
  profile?: CandidateProfile | null;
  unmapped: string[];
}) {
  const [roles, setRoles] = useState(
    () => profile?.experience?.map((role, id) => ({ role, id })) ?? [],
  );
  const [studies, setStudies] = useState(
    () => profile?.education?.map((study, id) => ({ study, id })) ?? [],
  );
  const [levelError, setLevelError] = useState(false);
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label="Full name"
          name="name"
          defaultValue={profile?.full_name ?? ""}
        />
        <Field
          label="Location"
          name="location"
          defaultValue={profile?.location ?? ""}
        />
        <Field
          label="Headline"
          name="headline"
          defaultValue={profile?.headline ?? ""}
        />
        <Field
          label="Years of experience"
          type="number"
          min={0}
          max={50}
          step="any"
          name="years"
          required
          defaultValue={profile?.years_experience ?? 0}
        />
        <div className="grid gap-1 self-start">
          <label htmlFor="level" className="text-sm font-semibold">
            Seniority
          </label>
          <select
            id="level"
            required
            name="seniority"
            className="h-11 rounded-lg border bg-background px-2 focus-visible:ring-2 focus-visible:ring-brand"
            defaultValue={profile?.seniority ?? ""}
            aria-invalid={levelError}
            aria-describedby={levelError ? "level-error" : undefined}
            onInvalid={() => setLevelError(true)}
            onChange={() => setLevelError(false)}
          >
            <option value="">Choose a level</option>
            {levels.map((l) => (
              <option key={l} value={l}>
                {l[0].toUpperCase() + l.slice(1)}
              </option>
            ))}
          </select>
          {levelError && (
            <p id="level-error" className="text-sm text-destructive">
              Choose a seniority level.
            </p>
          )}
        </div>
        <Field
          label="Primary roles"
          name="roles"
          defaultValue={profile?.primary_roles?.join(", ")}
        />
      </div>
      <div className="space-y-2">
        <Field
          label="Skills"
          name="skills"
          defaultValue={[...(profile?.skills ?? []), ...unmapped].join(", ")}
        />
        <p className="text-sm text-muted-foreground">
          Separate skills and roles with commas.
        </p>
        {unmapped.length > 0 && (
          <p className="rounded-lg bg-warning-surface p-3 text-sm wrap-anywhere">
            Check these unrecognized skills in the list above.{" "}
            {unmapped.join(", ")}
          </p>
        )}
      </div>
      <Lines label="Projects" name="projects" items={profile?.projects} />
      <section className="space-y-3">
        <h2 className="font-semibold">Experience</h2>
        {roles.map(({ role, id }, i) => {
          const key = "role" + i;
          return (
            <fieldset
              key={id}
              className="grid min-w-0 gap-3 rounded-xl border p-4"
            >
              <legend className="px-1 text-sm font-semibold">
                Role {i + 1}
              </legend>
              <input type="hidden" name="role" value={id} />
              <div className="grid gap-3 sm:grid-cols-2">
                <Field
                  label="Job title"
                  name={key + "title"}
                  defaultValue={role.title}
                  required
                  pattern=".*\S.*"
                />
                <Field
                  label="Company"
                  name={key + "company"}
                  defaultValue={role.company}
                  required
                  pattern=".*\S.*"
                />
                <Field
                  label="Start month"
                  name={key + "start"}
                  defaultValue={role.start ?? ""}
                  type="month"
                />
                <Field
                  label="End month (blank if current)"
                  name={key + "end"}
                  defaultValue={role.end ?? ""}
                  type="month"
                />
              </div>
              <Field
                label="Skills used"
                name={key + "skills"}
                defaultValue={role.skills_used?.join(", ")}
              />
              <Lines
                label="Highlights"
                name={key + "highlights"}
                items={role.highlights}
              />
              <Button
                type="button"
                variant="ghost"
                className="h-11 justify-self-end"
                onClick={() => setRoles(roles.filter((r) => r.id !== id))}
              >
                Remove role {i + 1}
              </Button>
            </fieldset>
          );
        })}
        <Button
          type="button"
          variant="outline"
          className="h-11"
          onClick={() =>
            setRoles([
              ...roles,
              {
                id: (roles.at(-1)?.id ?? -1) + 1,
                role: { title: "", company: "" } satisfies Experience,
              },
            ])
          }
        >
          Add experience
        </Button>
      </section>
      <section className="space-y-3">
        <h2 className="font-semibold">Education</h2>
        {studies.map(({ study, id }, i) => {
          const key = "study" + i;
          return (
            <fieldset
              key={id}
              className="grid min-w-0 gap-3 rounded-xl border p-4"
            >
              <legend className="px-1 text-sm font-semibold">
                Education {i + 1}
              </legend>
              <input type="hidden" name="study" value={id} />
              <div className="grid gap-3 sm:grid-cols-2">
                <Field
                  label="Institution"
                  name={key + "institution"}
                  defaultValue={study.institution}
                  required
                  pattern=".*\S.*"
                />
                <Field
                  label="Degree"
                  name={key + "degree"}
                  defaultValue={study.degree ?? ""}
                />
                <Field
                  label="Field of study"
                  name={key + "field"}
                  defaultValue={study.field ?? ""}
                />
                <Field
                  label="Graduation year"
                  name={key + "year"}
                  type="number"
                  min={1900}
                  max={2200}
                  defaultValue={study.graduation_year ?? ""}
                />
              </div>
              <Button
                type="button"
                variant="ghost"
                className="h-11 justify-self-end"
                onClick={() => setStudies(studies.filter((s) => s.id !== id))}
              >
                Remove education {i + 1}
              </Button>
            </fieldset>
          );
        })}
        <Button
          type="button"
          variant="outline"
          className="h-11"
          onClick={() =>
            setStudies([
              ...studies,
              {
                id: (studies.at(-1)?.id ?? -1) + 1,
                study: { institution: "" } satisfies Education,
              },
            ])
          }
        >
          Add education
        </Button>
      </section>
    </>
  );
}
