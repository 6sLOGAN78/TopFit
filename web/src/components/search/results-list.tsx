"use client";

import { useEffect, useRef, useState } from "react";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  metaApiMetaGetOptions,
  searchJobsApiJobsSearchGetInfiniteOptions,
} from "@/lib/api/@tanstack/react-query.gen";
import { guestSession } from "@/lib/session";
import { useImpressions } from "@/lib/impressions";
import { useParseModel } from "@/lib/parse-model";
import { toSearchQuery, type SearchUrlState } from "@/lib/search-params";
import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import { Skeleton } from "@/components/ui/skeleton";
import { DegradedNotice } from "./degraded-notice";
import { JobCard } from "./job-card";
import { isExpiredCursor, loadedText, LoadMore } from "./load-more";
import { SearchAlerts } from "./search-alerts";
import { FilterChips, takeFocus } from "./filter-chips";
import { ParseSummary } from "./parse-summary";
import { RelaxSuggestions } from "./relax-suggestions";
import { EXAMPLE_QUERIES } from "./search-hero";
import { SetAsideLine } from "./set-aside-line";

export function ResultsList({
  state,
  onSearch,
  onApply,
}: {
  state: SearchUrlState;
  onSearch: (q: string) => void;
  onApply: (state: SearchUrlState) => void;
}) {
  const client = useQueryClient();
  const meta = useQuery(metaApiMetaGetOptions());
  const parseModel = useParseModel(meta.data?.parse_models);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [loadedMore, setLoadedMore] = useState<string | null>(null);

  const session = useQuery({
    queryKey: ["private", "session"],
    queryFn: guestSession,
    gcTime: 0,
    retry: false,
  });
  const options = searchJobsApiJobsSearchGetInfiniteOptions({
    query: toSearchQuery(state, parseModel),
  });
  // Page one and every cursor must use the same cookie. An unavailable
  // bootstrap still allows anonymous search, under its own query key.
  const key = {
    ...options.queryKey[0],
    tags: [session.data?.user.id ?? "anonymous"],
  };
  const query = useInfiniteQuery({
    ...options,
    enabled: !session.isPending,
    queryKey: [key],
    gcTime: 0,
    initialPageParam: { query: toSearchQuery(state, parseModel) },
    getNextPageParam: (last) => last.next_cursor,
    retry: false,
  });

  useEffect(() => {
    if (query.isSuccess && takeFocus("heading")) headingRef.current?.focus();
  }, [query.isSuccess]);

  const pages = query.data?.pages ?? [];
  const items = pages.flatMap((p) => p.items);
  const first = pages[0];
  // Without a session the search belongs to nobody, so there is nothing to look up later.
  const searchLogId = session.data ? first?.search_log_id : null;
  const tracker = useImpressions(searchLogId);
  const degraded = first?.degraded ?? false;
  const parsed = first?.parsed;
  const relax = first?.relax ?? [];
  const canRelax = parsed !== undefined && relax.some((r) => r.count > 0);
  const nextCursor =
    pages.length > 0 ? pages[pages.length - 1].next_cursor : null;
  const loading = query.isPending;
  const searching = query.isFetching && !query.isFetchingNextPage;

  async function loadMore() {
    setLoadedMore("");
    const { data, isError } = await query.fetchNextPage();
    if (isError || !data || data.pages.length === pages.length) return;
    setLoadedMore(loadedText(data.pages[data.pages.length - 1].items.length));
  }

  function refresh() {
    setLoadedMore(null);
    headingRef.current?.focus();
    void client.resetQueries({ queryKey: [key], exact: true });
  }

  // Null until the user asks for more. Emptied meanwhile, so that an equal count is read again.
  const announcement = searching
    ? "Searching…"
    : (loadedMore ??
      (query.isError
        ? ""
        : `${items.length} ${items.length === 1 ? "job" : "jobs"} found`));

  return (
    <section className="flex flex-col gap-4" aria-label="Search results">
      {query.isError && !query.isFetchNextPageError ? (
        <SearchAlerts
          error={query.error}
          onRetry={() => {
            setLoadedMore(null);
            void query.refetch();
          }}
        />
      ) : null}
      {degraded ? <DegradedNotice /> : null}

      {parsed && first ? (
        <div className="flex flex-col gap-2">
          <ParseSummary parsed={parsed} />
          <FilterChips
            q={state.q}
            chips={parsed.chips ?? []}
            filters={parsed.filters}
            meta={meta.data}
            onApply={onApply}
          />
          <SetAsideLine
            universe={first.set_aside_universe}
            setAside={first.set_aside}
            filters={parsed.filters}
          />
        </div>
      ) : null}

      <div className="mt-2 flex items-baseline gap-2">
        <h2
          ref={headingRef}
          tabIndex={-1}
          className="text-base leading-normal font-semibold"
        >
          Top matches
        </h2>
        <p className="sr-only" aria-live="polite" role="status">
          {announcement}
        </p>
      </div>

      {loading ? (
        <div className="flex flex-col gap-4" aria-busy="true">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-44 rounded-xl" />
          ))}
        </div>
      ) : items.length === 0 && !query.isError ? (
        <Empty className="border">
          <EmptyHeader>
            <EmptyTitle className="text-base">
              {canRelax
                ? "No jobs match all your filters"
                : "No open jobs match this search"}
            </EmptyTitle>
            <EmptyDescription>
              {canRelax
                ? "Try removing one of the filters below, or search with different words."
                : "Try broader words, like one role or one skill. Or start from an example:"}
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            {canRelax && parsed ? (
              <RelaxSuggestions
                q={state.q}
                relax={relax}
                filters={parsed.filters}
                heading={false}
                onApply={onApply}
              />
            ) : (
              EXAMPLE_QUERIES.map((q) => (
                <Button
                  key={q}
                  type="button"
                  variant="outline"
                  onClick={() => onSearch(q)}
                  className="h-auto min-h-11 max-w-full px-4 font-semibold whitespace-normal"
                >
                  {q}
                </Button>
              ))
            )}
          </EmptyContent>
        </Empty>
      ) : (
        <div className="flex flex-col gap-4" aria-busy={searching}>
          {items.map((job) => (
            <JobCard
              key={job.id}
              job={job}
              searchLogId={searchLogId}
              tracker={tracker}
            />
          ))}
        </div>
      )}

      {nextCursor ? (
        <LoadMore
          failure={
            query.isFetchNextPageError
              ? isExpiredCursor(query.error)
                ? "expired"
                : "error"
              : null
          }
          loading={query.isFetchingNextPage}
          onLoad={() => void loadMore()}
          onRefresh={refresh}
        />
      ) : null}

      {items.length >= 1 && items.length <= 4 && parsed ? (
        <RelaxSuggestions
          q={state.q}
          relax={relax}
          filters={parsed.filters}
          heading
          onApply={onApply}
        />
      ) : null}

      {!nextCursor && items.length >= 5 ? (
        <p className="text-center text-sm leading-normal text-muted-foreground">
          That&apos;s every match for this search.
        </p>
      ) : null}
    </section>
  );
}
