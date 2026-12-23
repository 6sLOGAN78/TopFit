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
export function SiteHeader() {
  const path = usePathname();
  const params = useSearchParams();
  const current = params.toString();
  useEffect(() => {
    if (path === "/") lastSearch = current ? "/?" + current : "/";
  }, [path, current]);
  // Below `sm` the five links would wrap, so they move behind a menu button.
  const [menu, setMenu] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  return (
    <header
      className="border-b bg-background"
      onKeyDown={(e) => {
        if (e.key !== "Escape" || !menu) return;
        setMenu(false);
        toggle.current?.focus();
      }}
    >
      <div className="mx-auto flex min-h-14 w-full max-w-3xl flex-wrap items-center justify-between px-4 sm:px-6">
        <Link
          href="/"
          className="rounded-md text-base font-semibold outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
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
            "order-last w-full flex-col pb-2 sm:order-none sm:flex sm:w-auto sm:flex-row sm:gap-4 sm:pb-0",
            menu ? "flex" : "hidden",
          )}
        >
          {[
            ["/", "Search"],
            ["/feed", "For you"],
            ["/saved", "Saved"],
            ["/chat", "Chat"],
            ["/profile", "Profile"],
          ].map(([href, label]) => (
            <Link
              key={href}
              href={href === "/" && path !== "/" ? lastSearch : href}
              aria-current={path === href ? "page" : undefined}
              onClick={() => setMenu(false)}
              className="flex min-h-11 items-center rounded-md px-1 text-sm font-semibold whitespace-nowrap text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring aria-[current=page]:text-primary aria-[current=page]:underline aria-[current=page]:underline-offset-8 sm:px-2"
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
