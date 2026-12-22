import { Info } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

export function DegradedNotice({ feed = false }: { feed?: boolean }) {
  if (feed)
    return (
      <Alert role="status">
        <Info aria-hidden="true" />
        <AlertTitle>
          Showing matches based on your skills and preferences.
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
