"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Menu } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { SettingsSheet } from "./settings-sheet";

// The root header survives client-side navigation. Keep the previous search in this tab only.
let lastSearch = "/";

/** Three bars, longest first: a ranked list. */
function Mark() {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className="size-7">
      <rect width="32" height="32" rx="7" className="fill-brand" />
      <path
        d="M8 10.5h16M8 16h11M8 21.5h6"
        className="stroke-paper"
        strokeWidth="3"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function SiteHeader() {
  const path = usePathname();
  const params = useSearchParams();
  const current = params.toString();
  useEffect(() => {
    if (path === "/") lastSearch = current ? "/?" + current : "/";
  }, [path, current]);
  // Below `sm` the six links would wrap, so they move behind a menu button.
  const [menu, setMenu] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  return (
    <header
      className="border-b border-hairline bg-background"
      onKeyDown={(e) => {
        if (e.key !== "Escape" || !menu) return;
        setMenu(false);
        toggle.current?.focus();
      }}
    >
      <div className="mx-auto flex min-h-16 w-full max-w-6xl flex-wrap items-center justify-between px-4 sm:px-6">
        <Link
          href="/"
          className="flex min-h-11 items-center gap-2 rounded-md text-lg font-semibold"
        >
          <Mark />
          TopFit
        </Link>
        <Button
          ref={toggle}
          type="button"
          variant="ghost"
          aria-expanded={menu}
          aria-controls="site-nav"
          className="ml-auto h-11 px-3 text-sm font-semibold sm:hidden"
          onClick={() => setMenu(!menu)}
        >
          <Menu aria-hidden="true" className="size-5" />
          Menu
        </Button>
        <nav
          id="site-nav"
          aria-label="Jobs"
          className={cn(
            "order-last w-full flex-col pb-2 sm:order-none sm:flex sm:w-auto sm:flex-row sm:pb-0 md:gap-1",
            menu ? "flex" : "hidden",
          )}
        >
          {[
            ["/", "Search"],
            ["/feed", "For you"],
            ["/saved", "Saved"],
            ["/chat", "Chat"],
            ["/profile", "Profile"],
            ["/account", "Account"],
          ].map(([href, label]) => (
            <Link
              key={href}
              href={href === "/" && path !== "/" ? lastSearch : href}
              aria-current={path === href ? "page" : undefined}
              onClick={() => setMenu(false)}
              className="flex min-h-11 items-center rounded-lg px-2 text-sm font-semibold whitespace-nowrap text-muted-foreground hover:text-foreground aria-[current=page]:text-primary aria-[current=page]:underline aria-[current=page]:decoration-2 aria-[current=page]:underline-offset-8 md:px-3"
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
