"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";
import { useQuery } from "@tanstack/react-query";
import { CircleAlert } from "lucide-react";
import { metaApiMetaGetOptions } from "@/lib/api/@tanstack/react-query.gen";
import { formatCount } from "@/lib/format";
import { HeroWaves } from "@/components/landing/hero-waves";
import { JobPile } from "@/components/landing/job-pile";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";

export const EXAMPLE_QUERIES = [
  "backend python bengaluru 10 LPA remote ok",
  "react frontend developer pune hybrid",
  "data analyst fresher sql",
  "devops kubernetes remote india",
] as const;

export const BLANK_QUERY_MESSAGE = "Type a role, skill or city to search.";

const neverChanges = () => () => {};

export function SearchHero({ onSearch }: { onSearch: (q: string) => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const errorId = useId();
  const [value, setValue] = useState("");
  const [error, setError] = useState(false);
  const meta = useQuery(metaApiMetaGetOptions());
  // False while hydrating. The header asks for the same data and can have it before this
  // Suspense boundary hydrates, but the server rendered the skeleton.
  const hydrated = useSyncExternalStore(
    neverChanges,
    () => true,
    () => false,
  );

  useEffect(() => {
    if (window.matchMedia("(pointer: fine)").matches) inputRef.current?.focus();
  }, []);

  function submit(q: string) {
    if (q.trim() === "") {
      setError(true);
      inputRef.current?.focus();
      return;
    }
    setError(false);
    onSearch(q.trim());
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    submit(value);
  }

  return (
    <section
      data-surface="navy"
      className="relative overflow-x-clip bg-navy pb-24 text-on-dark"
    >
      <HeroWaves />
      <div className="relative mx-auto grid w-full max-w-6xl items-center gap-14 px-4 pt-14 pb-16 sm:px-6 lg:grid-cols-[minmax(0,1fr)_22rem] lg:gap-20 lg:pt-20 lg:pb-24">
        <div className="flex min-w-0 flex-col gap-8">
          <div className="flex flex-col gap-5">
            <h1 className="text-[2.75rem] leading-[1.08] font-semibold text-balance text-on-dark sm:text-6xl lg:text-7xl">
              Find open jobs that fit you
            </h1>
            <p className="max-w-xl text-lg leading-relaxed text-on-dark/80">
              Say what you want in plain words. TopFit reads fresh listings from
              public job boards, puts the best matches first and tells you why
              each one is there.
            </p>
          </div>

          <form
            onSubmit={onSubmit}
            noValidate
            role="search"
            className="flex w-full max-w-2xl flex-col gap-2"
          >
            <div className="flex flex-col gap-2 sm:flex-row">
              <label htmlFor="hero-q" className="sr-only">
                What job are you looking for?
              </label>
              <Input
                id="hero-q"
                ref={inputRef}
                value={value}
                onChange={(e) => setValue(e.target.value)}
                placeholder="e.g. backend python bengaluru 10 LPA remote ok"
                autoComplete="off"
                maxLength={500}
                aria-invalid={error}
                aria-describedby={error ? errorId : undefined}
                className="h-13 bg-paper px-4 text-base text-ink placeholder:text-ink-muted dark:bg-paper sm:flex-1"
              />
              <Button
                type="submit"
                className="h-13 bg-brand px-6 text-base text-paper hover:bg-brand-hover max-sm:w-full"
              >
                Search jobs
              </Button>
            </div>
            {error ? (
              <p
                id={errorId}
                className="flex items-center gap-1 text-sm leading-normal text-on-dark"
              >
                <CircleAlert className="size-4" aria-hidden="true" />
                {BLANK_QUERY_MESSAGE}
              </p>
            ) : null}
          </form>

          <div className="flex flex-col gap-2">
            <p className="text-sm text-on-dark/80">
              Or start with one of these
            </p>
            <div className="flex flex-wrap items-center gap-2">
              {EXAMPLE_QUERIES.map((q) => (
                <Button
                  key={q}
                  type="button"
                  variant="outline"
                  onClick={() => {
                    setValue(q);
                    submit(q);
                  }}
                  className="h-auto min-h-11 max-w-full whitespace-normal border-on-dark/40 bg-transparent px-4 font-normal text-on-dark hover:bg-on-dark/10 hover:text-on-dark dark:border-on-dark/40 dark:bg-transparent dark:hover:bg-on-dark/10"
                >
                  {q}
                </Button>
              ))}
            </div>
          </div>

          {!hydrated || meta.isPending ? (
            <Skeleton className="h-5 w-56 bg-on-dark/15" />
          ) : meta.data ? (
            <p className="text-sm leading-normal text-on-dark/80">
              <span className="font-semibold text-on-dark tabular-nums">
                {formatCount(meta.data.active_jobs)}
              </span>{" "}
              open jobs in the index right now
            </p>
          ) : null}
        </div>
        <div className="mx-auto h-72 w-60 sm:h-80 sm:w-64 lg:mx-0 lg:h-[25rem] lg:w-[19rem]">
          <JobPile />
        </div>
      </div>
    </section>
  );
}
