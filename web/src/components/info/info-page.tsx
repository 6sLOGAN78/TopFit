import Link from "next/link";
import type { ReactNode } from "react";
import facts from "@/content/site-facts.json";

const date = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "long",
  timeZone: "UTC",
});

/** A page of plain text: one title, a short summary, then sections. */
export function InfoPage({
  title,
  summary,
  children,
}: {
  title: string;
  summary: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto w-full max-w-[672px] space-y-10 px-4 py-8 leading-relaxed">
      <header className="space-y-3">
        <h1 className="text-3xl leading-tight font-semibold text-balance sm:text-4xl">
          {title}
        </h1>
        <p className="text-sm text-muted-foreground">
          Last updated{" "}
          <time dateTime={facts.lastUpdated}>
            {date.format(new Date(facts.lastUpdated))}
          </time>
        </p>
        <div className="space-y-3 rounded-xl bg-surface p-4">{summary}</div>
      </header>
      {children}
    </div>
  );
}

export function Section({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export function List({ children }: { children: ReactNode }) {
  return <ul className="list-disc space-y-2 pl-5">{children}</ul>;
}

/** A name with its explanation below it, which reads well on a phone. */
export function Terms({ rows }: { rows: [term: string, text: ReactNode][] }) {
  return (
    <dl className="divide-y divide-hairline border-y border-hairline">
      {rows.map(([term, text]) => (
        <div key={term} className="space-y-1 py-3">
          <dt className="font-semibold">{term}</dt>
          <dd>{text}</dd>
        </div>
      ))}
    </dl>
  );
}

const LINK = "font-semibold text-primary underline underline-offset-4";

export function TextLink({
  href,
  children,
}: {
  href: string;
  children: ReactNode;
}) {
  if (href.startsWith("/"))
    return (
      <Link href={href} className={LINK}>
        {children}
      </Link>
    );
  return (
    <a href={href} rel="noreferrer" className={LINK}>
      {children}
    </a>
  );
}
