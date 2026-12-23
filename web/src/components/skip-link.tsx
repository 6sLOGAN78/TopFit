"use client";

/** The first focusable element on every page. */
export function SkipLink() {
  return (
    <a
      href="#main"
      // Moving focus by hand keeps "#main" out of the URL and the router.
      onClick={(e) => {
        e.preventDefault();
        document.getElementById("main")?.focus();
      }}
      className="sr-only font-semibold focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:flex focus:min-h-11 focus:items-center focus:rounded-lg focus:bg-primary focus:px-4 focus:text-primary-foreground"
    >
      Skip to main content
    </a>
  );
}
