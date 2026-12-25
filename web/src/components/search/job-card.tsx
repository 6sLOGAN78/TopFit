"use client";

import Link from "next/link";
import {
  useEffect,
  useId,
  useImperativeHandle,
  useRef,
  type ReactNode,
  type Ref,
} from "react";
import {
  Ban,
  Building2,
  Check,
  CircleCheck,
  CircleHelp,
  Globe,
  TriangleAlert,
} from "lucide-react";
import type { JobResult } from "@/lib/api";
import {
  formatChecked,
  formatPosted,
  formatSalary,
  placeText,
  regionTag,
  staleReasons,
  type RegionTag,
} from "@/lib/format";
import { onOpened, type ImpressionTracker } from "@/lib/impressions";
import { cn } from "@/lib/utils";
import { buttonVariants } from "@/components/ui/button";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";

type TagStyle = "neutral" | "outline" | "green" | "purple" | "orange";

const TAG_BASE =
  "inline-flex h-5 items-center gap-1 rounded-sm px-2 text-xs leading-[1.4] font-semibold whitespace-nowrap [&_svg]:size-3 [&_svg]:shrink-0";

const TAG_STYLES: Record<TagStyle, string> = {
  neutral: "bg-surface text-foreground",
  outline: "border border-hairline-strong bg-transparent text-muted-foreground",
  green: "bg-success-surface text-success",
  purple: "bg-brand-tint text-brand-tint-foreground",
  orange: "bg-warning-surface text-warning",
};

function tagClass(style: TagStyle, extra?: string) {
  return cn(TAG_BASE, TAG_STYLES[style], extra);
}

const REGION_ICONS = {
  Globe,
  CircleHelp,
  Building2,
} as const;

function RegionBadge({ tag }: { tag: RegionTag }) {
  const Icon = tag.icon ? REGION_ICONS[tag.icon] : null;
  return (
    <span className={tagClass(tag.style)}>
      {Icon ? <Icon aria-hidden="true" /> : null}
      {tag.text}
    </span>
  );
}

function lowerFirst(s: string) {
  return s.charAt(0).toLowerCase() + s.slice(1);
}

function StaleTag({ reasons }: { reasons: JobResult["ghost_reasons"] }) {
  const sentences = staleReasons(reasons);
  const label = `May be stale: ${sentences
    .map((s) => lowerFirst(s).replace(/\.$/, ""))
    .join("; ")}`;
  return (
    <Popover>
      <PopoverTrigger
        aria-label={label}
        className={tagClass(
          "orange",
          "relative cursor-pointer after:absolute after:inset-x-0 after:-inset-y-3",
        )}
      >
        <TriangleAlert aria-hidden="true" />
        May be stale
      </PopoverTrigger>
      <PopoverContent align="start" className="gap-2">
        <ul className="list-disc pl-4 text-sm leading-normal">
          {sentences.map((s) => (
            <li key={s}>{s}</li>
          ))}
        </ul>
        <p className="text-xs leading-[1.4] text-muted-foreground">
          We show it anyway, ranked lower. Check the original posting before
          applying.
        </p>
      </PopoverContent>
    </Popover>
  );
}

function SkillRow({ job }: { job: JobResult }) {
  const matched = new Set(job.matched_skills.map((s) => s.toLowerCase()));
  const hits = job.skills.filter((s) => matched.has(s.toLowerCase()));
  const others = job.skills.filter((s) => !matched.has(s.toLowerCase()));
  const shown = [...hits, ...others].slice(0, 6);
  if (shown.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-2" aria-label="Skills">
      {shown.map((skill) => {
        const isHit = matched.has(skill.toLowerCase());
        const hitIndex = hits.indexOf(skill);
        const style: TagStyle = isHit && hitIndex < 3 ? "purple" : "neutral";
        return (
          <li key={skill} className={tagClass(style)}>
            {isHit ? (
              <>
                <Check aria-hidden="true" />
                <span className="sr-only">matches your search: </span>
              </>
            ) : null}
            {skill}
          </li>
        );
      })}
    </ul>
  );
}

export function isHttpUrl(url: string): boolean {
  return /^https?:\/\//i.test(url);
}

/** The job's own page. The log ID lets it explain the rank in the user's own results. */
export function jobPath(id: number, searchLogId?: string | null): string {
  return `/jobs/${id}${searchLogId ? `?from=${encodeURIComponent(searchLogId)}` : ""}`;
}

function Absolute({ iso, children }: { iso: string; children: ReactNode }) {
  return (
    <time dateTime={iso} title={new Date(iso).toLocaleString("en-IN")}>
      {children}
    </time>
  );
}

/** Fit, closed, place, salary and staleness, shared by the card and the job page. */
export function JobTags({
  job,
  closed = false,
  personal = false,
}: {
  job: JobResult;
  closed?: boolean;
  personal?: boolean;
}) {
  const region = regionTag(job);
  const salary = formatSalary(job);
  if (personal && job.salary_min_lpa == null && job.salary_max_lpa == null)
    salary.text = "Salary not listed";

  const salaryTag = salary.estimate ? (
    <Tooltip>
      <TooltipTrigger
        render={<span tabIndex={0} />}
        className={tagClass(
          salary.style,
          "relative tabular-nums after:absolute after:inset-x-0 after:-inset-y-3",
        )}
      >
        {salary.text}
      </TooltipTrigger>
      <TooltipContent>
        Estimated by Adzuna. The employer did not state a salary.
      </TooltipContent>
    </Tooltip>
  ) : (
    <span className={tagClass(salary.style, "tabular-nums")}>
      {salary.text}
    </span>
  );

  return (
    <div className="flex flex-wrap gap-2">
      {job.fit_label ? (
        <span
          className={tagClass(
            job.fit_label === "Strong fit" ? "green" : "purple",
          )}
        >
          {job.fit_label === "Strong fit" ? (
            <CircleCheck aria-hidden="true" />
          ) : (
            <Check aria-hidden="true" />
          )}
          {job.fit_label}
        </span>
      ) : null}
      {closed ? (
        <span className={tagClass("orange")}>
          <Ban aria-hidden="true" />
          Closed
        </span>
      ) : null}
      {personal && job.remote_eligibility === "unknown" ? (
        <span className={tagClass("outline")}>
          <CircleHelp aria-hidden="true" />
          Eligibility unknown
        </span>
      ) : null}
      {region ? <RegionBadge tag={region} /> : null}
      {salaryTag}
      {job.ghost_reasons.length > 0 ? (
        <StaleTag reasons={job.ghost_reasons} />
      ) : null}
    </div>
  );
}

/** Where the listing came from, when it was posted and when we last saw it open. */
export function JobSourceLine({
  job,
  now = new Date(),
}: {
  job: JobResult;
  now?: Date;
}) {
  const postedIso = job.posted_at ?? job.first_seen_at;

  return (
    <p className="text-xs leading-[1.4] text-muted-foreground">
      via {job.source_display_name},{" "}
      <Absolute iso={postedIso}>{formatPosted(job, now)}</Absolute>,{" "}
      <Absolute iso={job.last_seen_at}>
        {formatChecked(job.last_seen_at, now)}
      </Absolute>
    </p>
  );
}

const PAPERS = [
  "bg-tint-sky",
  "bg-tint-peach",
  "bg-tint-lavender",
  "bg-tint-mint",
  "bg-tint-rose",
  "bg-tint-yellow",
];

/** The company's first letter. One company always gets the same colour. */
function CompanyTile({ name }: { name: string | null }) {
  const text = name?.trim() || "?";
  const sum = [...text].reduce((n, c) => n + c.codePointAt(0)!, 0);
  return (
    <span
      aria-hidden="true"
      className={cn(
        "flex size-11 shrink-0 items-center justify-center rounded-lg text-lg font-semibold text-ink",
        PAPERS[sum % PAPERS.length],
      )}
    >
      {[...text][0].toUpperCase()}
    </span>
  );
}

export function JobCard({
  job,
  now = new Date(),
  actions,
  closed = false,
  personal = false,
  headingId,
  searchLogId,
  tracker,
  ref,
}: {
  job: JobResult;
  now?: Date;
  actions?: ReactNode;
  closed?: boolean;
  personal?: boolean;
  /** Set to make the heading a focus target for links within the page. */
  headingId?: string;
  /** The user's own search that listed this job, when known. */
  searchLogId?: string | null;
  /** Counts the card as seen. Only for lists that come from a search. */
  tracker?: ImpressionTracker | null;
  ref?: Ref<HTMLElement>;
}) {
  const generatedId = useId();
  const titleId = headingId ?? generatedId;
  const card = useRef<HTMLElement>(null);
  useImperativeHandle(ref, () => card.current!, []);
  useEffect(() => tracker?.observe(card.current!, job.id), [tracker, job.id]);

  return (
    <article
      ref={card}
      tabIndex={personal ? -1 : undefined}
      aria-labelledby={titleId}
      className="flex min-w-0 flex-col gap-3 rounded-xl border border-hairline bg-card p-5 wrap-anywhere transition-colors duration-150 hover:border-hairline-strong sm:p-6"
    >
      <div className="flex min-w-0 gap-4">
        <CompanyTile name={job.company} />
        <div className="min-w-0">
          <h3
            id={titleId}
            tabIndex={headingId ? -1 : undefined}
            className="rounded-sm text-lg leading-snug font-semibold text-foreground"
          >
            {/* A list has 20 or more cards, so do not prefetch a page for each. */}
            <Link
              href={jobPath(job.id, searchLogId)}
              prefetch={false}
              {...onOpened(job.id, searchLogId, "click")}
              className="relative block rounded-sm underline-offset-4 after:absolute after:inset-x-0 after:-inset-y-2.5 hover:underline"
            >
              <span className="line-clamp-2">{job.title}</span>
            </Link>
          </h3>
          <p className="mt-0.5 text-sm leading-normal wrap-anywhere text-charcoal">
            {job.company ?? "Company not stated"}, {placeText(job)}
          </p>
        </div>
      </div>
      <JobTags job={job} closed={closed} personal={personal} />
      <SkillRow job={job} />
      {job.reasons?.length ? (
        <ul className="list-disc pl-4 text-sm leading-normal">
          {job.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      ) : job.why_matched ? (
        <p className="text-sm leading-normal text-muted-foreground">
          <span className="sr-only">Why it matched: </span>
          {job.why_matched}
        </p>
      ) : null}
      {job.missing_skills?.length ? (
        <p className="text-sm text-muted-foreground">
          Missing skills: {job.missing_skills.join(", ")}
        </p>
      ) : null}
      {job.concerns?.length ? (
        <p className="text-sm text-warning">
          Consider: {job.concerns.join("; ")}
        </p>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline pt-4">
        <JobSourceLine job={job} now={now} />
        <div className="flex flex-wrap items-center gap-2">
          {actions}
          {!closed && isHttpUrl(job.url) ? (
            <a
              href={job.url}
              target="_blank"
              rel="noopener noreferrer"
              {...onOpened(job.id, searchLogId, "apply_click")}
              className={cn(
                buttonVariants({ variant: "outline" }),
                "h-11 shrink-0 px-4 text-sm font-semibold",
              )}
            >
              {personal ? "Open" : "View posting"}
              <span className="sr-only">(opens in a new tab)</span>
            </a>
          ) : null}
        </div>
      </div>
    </article>
  );
}
