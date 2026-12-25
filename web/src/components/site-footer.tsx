/** Columns after the footer blocks by Tailark (https://tailark.com), MIT. */
import Link from "next/link";
import facts from "@/content/site-facts.json";

const COLUMNS: { title: string; links: [href: string, label: string][] }[] = [
  {
    title: "Find a job",
    links: [
      ["/", "Search"],
      ["/chat", "Chat"],
      ["/onboarding", "Upload a resume"],
    ],
  },
  {
    title: "About this site",
    links: [
      ["/about", "About"],
      ["/evals", "Test results"],
      ["/privacy", "Privacy"],
      [facts.repositoryUrl, "Source code"],
    ],
  },
];

export function SiteFooter() {
  return (
    <footer className="mt-16 border-t border-hairline bg-surface">
      <div className="mx-auto grid w-full max-w-6xl gap-10 px-4 py-12 text-sm sm:px-6 md:grid-cols-[2fr_1fr_1fr]">
        <div className="max-w-sm space-y-2">
          <p className="text-base font-semibold">TopFit</p>
          <p className="leading-relaxed text-muted-foreground">
            Job data from public job boards. Each listing links to its original
            source. TopFit is a portfolio project, not a recruiter.
          </p>
        </div>
        {COLUMNS.map(({ title, links }) => (
          <nav key={title} aria-label={title}>
            <h2 className="font-semibold">{title}</h2>
            <ul className="mt-1">
              {links.map(([href, label]) => (
                <li key={href}>
                  <Link
                    href={href}
                    className="inline-flex min-h-11 min-w-11 items-center rounded-md text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
                  >
                    {label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        ))}
      </div>
    </footer>
  );
}
