"use client";

import {
  useEffect,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { guestSession, onGuestExpiry } from "@/lib/session";
import {
  followTheme,
  readTheme,
  subscribeTheme,
  writeTheme,
  type Theme,
} from "@/lib/theme";

/** The stored choice. The server renders "system", as it cannot know it. */
export function useTheme() {
  const theme = useSyncExternalStore<Theme>(
    subscribeTheme,
    readTheme,
    () => "system",
  );
  return { theme, setTheme: writeTheme };
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  useEffect(followTheme, []);
  return children;
}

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
      <ThemeProvider>
        <TooltipProvider>{children}</TooltipProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}
