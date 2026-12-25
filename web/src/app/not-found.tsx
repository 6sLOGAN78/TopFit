import type { Metadata } from "next";
import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";

export const metadata: Metadata = { title: "Page not found | TopFit" };

// Next's own page brings its own colours, which cannot be read in the dark theme.
export default function NotFound() {
  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-16 sm:px-6">
      <h1 className="text-3xl leading-tight font-semibold text-balance sm:text-4xl">
        Page not found
      </h1>
      <p className="mt-2 text-base text-muted-foreground">
        There is nothing at this address.
      </p>
      <Link href="/" className={buttonVariants({ className: "mt-6 h-11" })}>
        Search jobs
      </Link>
    </div>
  );
}
