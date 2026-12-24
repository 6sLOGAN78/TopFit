import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import "./globals.css";
import { Inter } from "next/font/google";
import { cn } from "@/lib/utils";
import { Providers } from "./providers";
import { SiteHeader } from "@/components/search/site-header";
import { SkipLink } from "@/components/skip-link";
import { THEME_SCRIPT } from "@/lib/theme";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

export const metadata: Metadata = {
  title: "TopFit · Jobs ranked for you",
  description: "Search fresh, open jobs and see why each one matched.",
};

// Every HTML document needs a fresh CSP nonce from proxy.ts.
export const dynamic = "force-dynamic";

export default async function RootLayout({ children }: LayoutProps<"/">) {
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    <html
      lang="en"
      className={cn("h-full antialiased", "font-sans", inter.variable)}
      // The script below sets data-theme before React hydrates.
      suppressHydrationWarning
    >
      <head>
        {/* The browser hides the nonce attribute from React, hence the suppression. */}
        <script
          nonce={nonce}
          suppressHydrationWarning
          dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }}
        />
      </head>
      <body className="flex min-h-full flex-col">
        <SkipLink />
        <Providers>
          <SiteHeader />
          <main id="main" tabIndex={-1} className="flex-1">
            {children}
          </main>
          <footer className="mt-12 border-t py-6">
            <div className="mx-auto w-full max-w-3xl px-4 text-xs leading-[1.4] text-muted-foreground sm:px-6">
              <p>
                Job data from public job boards. Each listing links to its
                original source.
              </p>
              <nav aria-label="About this site" className="mt-1 flex gap-6">
                {[
                  ["/about", "About"],
                  ["/evals", "Test results"],
                  ["/privacy", "Privacy"],
                ].map(([href, label]) => (
                  <Link
                    key={href}
                    href={href}
                    className="flex min-h-11 min-w-11 items-center rounded-md font-semibold underline underline-offset-4 hover:text-foreground"
                  >
                    {label}
                  </Link>
                ))}
              </nav>
            </div>
          </footer>
        </Providers>
      </body>
    </html>
  );
}
