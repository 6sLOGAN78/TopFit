"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useEffect } from "react";
import { SettingsSheet } from "./settings-sheet";

// The root header survives client-side navigation. Keep the previous search in this tab only.
let lastSearch = "/";
export function SiteHeader() {
  const path = usePathname();
  const params = useSearchParams();
  const current = params.toString();
  useEffect(() => {
    if (path === "/") lastSearch = current ? "/?" + current : "/";
  }, [path, current]);
  return (
    <header className="border-b bg-background">
      <div className="mx-auto flex min-h-14 w-full max-w-3xl items-center justify-between px-4 sm:px-6">
        <Link
          href="/"
          className="rounded-md text-base font-semibold outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          TopFit
        </Link>
        <nav aria-label="Jobs" className="flex gap-0 sm:gap-4">
          {[
            ["/", "Search"],
            ["/feed", "For you"],
            ["/saved", "Saved"],
          ].map(([href, label]) => (
            <Link
              key={href}
              href={href === "/" && path !== "/" ? lastSearch : href}
              aria-current={path === href ? "page" : undefined}
              className="flex min-h-11 items-center rounded-md px-1 text-sm max-[360px]:text-xs font-semibold whitespace-nowrap text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring aria-[current=page]:text-primary aria-[current=page]:underline aria-[current=page]:underline-offset-8 sm:px-2"
            >
              {label}
            </Link>
          ))}
        </nav>
        <SettingsSheet />
      </div>
    </header>
  );
}
