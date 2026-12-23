import type { MatchBreakdown as Match } from "@/lib/api";

const LABELS: Record<string, string> = {
  sem: "Similar to your search",
  lex: "Keyword match",
  skill: "Skills",
  role: "Role",
  seniority: "Seniority",
  location: "Location",
  salary: "Salary",
  recency: "Freshness",
  pref: "Your preferences",
  feedback: "Your saves and skips",
};

/** Points out of 100 for the whole score, with one decimal. */
const points = (value: number) => Math.round(value * 1000) / 10;
const percent = (value: number, scale: number) =>
  `${scale > 0 ? Math.min(100, (value / scale) * 100) : 0}%`;

/** What each part of the score added, largest first. Bars share one scale. */
export function MatchBreakdown({ match }: { match: Match }) {
  const features = [...match.features].sort(
    (a, b) => b.contribution - a.contribution,
  );
  const scale = Math.max(
    0,
    ...features.map((f) => Math.max(f.maximum ?? 0, f.contribution)),
  );
  const omitted = match.omitted ?? [];
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm leading-normal text-muted-foreground">
        {match.basis === "search"
          ? "These points help explain where this job came in your results."
          : "These points compare this job with your profile."}{" "}
        They are not your chance of being hired.
      </p>
      <ul className="flex flex-col gap-3" aria-label="Match points">
        {features.map((feature) => (
          <li key={feature.name} className="flex flex-col gap-1">
            <div className="flex flex-wrap justify-between gap-x-4 text-sm leading-normal">
              <span>{LABELS[feature.name] ?? feature.name}</span>{" "}
              <span className="text-muted-foreground tabular-nums">
                {points(feature.contribution)}
                {feature.maximum != null
                  ? ` of ${points(feature.maximum)}`
                  : ""}{" "}
                points
              </span>
            </div>
            <div aria-hidden="true" className="relative h-2">
              {feature.maximum != null ? (
                <div
                  className="absolute inset-y-0 left-0 rounded-full bg-hairline-strong"
                  style={{ width: percent(feature.maximum, scale) }}
                />
              ) : null}
              <div
                className="absolute inset-y-0 left-0 rounded-full bg-primary"
                style={{ width: percent(feature.contribution, scale) }}
              />
            </div>
          </li>
        ))}
      </ul>
      {match.basis === "profile" ? (
        <p className="text-sm leading-normal text-muted-foreground">
          Text similarity and your saves are only compared within a list of
          results, so they are left out here.
          {omitted.includes("role")
            ? " The role could not be compared this time."
            : ""}
        </p>
      ) : null}
    </div>
  );
}
