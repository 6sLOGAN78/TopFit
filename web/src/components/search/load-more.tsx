import { CircleAlert, Clock } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";

export type LoadMoreFailure = "expired" | "error" | null;

/** The API refuses a cursor that is a day old, or whose list no longer exists. */
export function isExpiredCursor(error: unknown): boolean {
  const body = error as { error?: { message?: string } } | null;
  return body?.error?.message === "invalid_cursor";
}

/** What to announce once a page of ``added`` jobs has arrived. */
export function loadedText(added: number): string {
  if (added === 0) return "No more jobs";
  return `${added} more ${added === 1 ? "job" : "jobs"} loaded`;
}

/** The end of a paged list. One button takes every role, so keyboard focus stays on it. */
export function LoadMore({
  failure,
  loading,
  disabled = false,
  label = "Load more jobs",
  onLoad,
  onRefresh,
}: {
  failure: LoadMoreFailure;
  loading: boolean;
  disabled?: boolean;
  label?: string;
  onLoad: () => void;
  onRefresh: () => void;
}) {
  const expired = failure === "expired";
  const blocked = loading || disabled;
  return (
    <>
      {failure && !loading ? (
        <Alert variant={expired ? "default" : "destructive"}>
          {expired ? (
            <Clock aria-hidden="true" />
          ) : (
            <CircleAlert aria-hidden="true" />
          )}
          <AlertTitle>
            {expired ? "This list has expired." : "Couldn’t load more jobs"}
          </AlertTitle>
          <AlertDescription className="text-foreground">
            {expired
              ? "The jobs above are still here. Refresh to get an up-to-date list."
              : "The jobs above are still here. Try again in a moment."}
          </AlertDescription>
        </Alert>
      ) : null}
      <Button
        type="button"
        variant="outline"
        aria-disabled={blocked}
        onClick={() => {
          if (!blocked) (expired ? onRefresh : onLoad)();
        }}
        className="h-11 w-full px-4 font-semibold aria-disabled:opacity-50 sm:mx-auto sm:w-auto"
      >
        {loading ? (
          <>
            <Spinner aria-hidden="true" />
            Loading more jobs…
          </>
        ) : expired ? (
          "Refresh results"
        ) : failure ? (
          "Retry"
        ) : (
          label
        )}
      </Button>
    </>
  );
}
