import { Info } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

/** `on` is where the notice is shown: each place falls back to something different. */
export function DegradedNotice({
  on = "search",
}: {
  on?: "search" | "feed" | "chat";
}) {
  if (on !== "search")
    return (
      <Alert role="status">
        <Info aria-hidden="true" />
        <AlertTitle>
          {on === "feed"
            ? "Showing matches based on your skills and preferences."
            : "Smart ranking is unavailable right now, so these jobs use simpler ranking."}
        </AlertTitle>
      </Alert>
    );
  return (
    <Alert className="border-border">
      <Info className="text-muted-foreground" aria-hidden="true" />
      <AlertTitle className="text-foreground">
        Using simple search rules
      </AlertTitle>
      <AlertDescription className="text-muted-foreground">
        Smart query reading is unavailable right now, so we read your search
        with rules only. Check the filters above and fix any we got wrong.
      </AlertDescription>
    </Alert>
  );
}
