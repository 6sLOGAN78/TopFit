import type { QueryClient } from "@tanstack/react-query";
import { bootstrapGuestApiAuthGuestPost } from "./api";
import { createClient } from "./api/client";
import { client } from "./api/client.gen";
import type { GuestSession } from "./api/types.gen";

// One concurrent bootstrap per tab. Never persist credentials in browser storage.
let current: Promise<GuestSession> | undefined;
export function guestSession(): Promise<GuestSession> {
  current ??= bootstrapGuestApiAuthGuestPost({
    credentials: "include",
    headers: { "X-Guest-Bootstrap": "1" },
    throwOnError: true,
  })
    .then(({ data }) => data)
    .catch((error: unknown) => {
      current = undefined;
      throw error;
    });
  return current;
}

const expiryListeners = new Set<() => void>();
export function onGuestExpiry(listener: () => void) {
  expiryListeners.add(listener);
  return () => {
    expiryListeners.delete(listener);
  };
}

export function clearGuestSession() {
  current = undefined;
}

/**
 * Take over the session that logging in, signing up or logging out left in the cookie.
 * Everything cached belongs to the previous user, unless it is the same one.
 */
export function changeSession(
  client: QueryClient,
  next: GuestSession | null,
  sameUser = false,
) {
  current = next ? Promise.resolve(next) : undefined;
  if (!sameUser) {
    // Stops chat streams and empties the chat before the caches go.
    window.dispatchEvent(new Event("rk:private-data-cleared"));
    client.clear();
  }
  if (next) client.setQueryData(["private", "session"], next);
}

/**
 * For requests the user did not ask for. A refused one must not clear the session, because
 * that would empty the page the user is reading.
 */
export const trackingClient = createClient();

if (typeof window !== "undefined") {
  const authorize = async (request: Request) => {
    const url = new URL(request.url);
    if (url.origin !== window.location.origin) {
      throw new Error("Expected same-origin API request");
    }
    if (
      !["GET", "HEAD", "OPTIONS"].includes(request.method) &&
      url.pathname !== "/api/auth/guest" &&
      !url.pathname.startsWith("/api/admin/")
    ) {
      const session = await guestSession();
      request.headers.set("X-CSRF-Token", session.csrf_token);
    }
    return request;
  };
  for (const c of [client, trackingClient]) {
    c.setConfig({ credentials: "include" });
    c.interceptors.request.use(authorize);
  }
  client.interceptors.response.use((response, request) => {
    const { pathname } = new URL(request.url);
    // A missing session is a 403 at login. A 401 there means wrong details.
    const wrongDetails =
      pathname === "/api/auth/login" && response.status === 401;
    if (
      [401, 403].includes(response.status) &&
      pathname !== "/api/auth/guest" &&
      !wrongDetails
    ) {
      clearGuestSession();
      for (const notify of expiryListeners) notify();
    }
    return response;
  });
}
