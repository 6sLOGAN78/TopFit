"use client";

import { useEffect, useState, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { guestSession, onGuestExpiry } from "@/lib/session";

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 60_000, refetchOnWindowFocus: false },
        },
      }),
  );
  useEffect(() => {
    void guestSession().catch(() => undefined);
    return onGuestExpiry(() => {
      // Drop the old owner immediately. Retrying a private read requires a fresh bootstrap.
      client.setQueryData(["private", "session"], null);
    });
  }, [client]);
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}
