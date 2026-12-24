// @vitest-environment jsdom
// The real SDK, session interceptors and QueryClient against an in-memory API.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { client as apiClient } from "@/lib/api/client.gen";
import { changeSession, clearGuestSession } from "@/lib/session";
import { AccountPanel } from "./account-panel";

const replace = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));

const GUEST = "0f8fad5b-d9cb-469f-a165-70867728950e";
const ACCOUNT = "7c9e6679-7425-40de-944b-e07fc1f90ae7";
const EMAIL = "asha@example.com";
const PASSWORD = "correct horse battery";

const session = (id: string, email: string | null, csrf_token: string) => ({
  user: { id, email, is_guest: !email },
  csrf_token,
});
const json = (body: unknown, status = 200, headers = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
const refusal = (status: number, message: string, headers = {}) =>
  json({ error: { code: "x", message } }, status, headers);

let answers: Map<string, () => Response>;
let sent: { route: string; csrf: string | null; body: unknown }[];

beforeEach(() => {
  sent = [];
  answers = new Map([
    ["POST /api/auth/guest", () => json(session(GUEST, null, "guest-token"))],
    ["POST /api/auth/logout", () => new Response(null, { status: 204 })],
  ]);
  apiClient.setConfig({
    baseUrl: window.location.origin,
    fetch: (async (request: Request) => {
      const route = `${request.method} ${new URL(request.url).pathname}`;
      const body = await request.text();
      sent.push({
        route,
        csrf: request.headers.get("X-CSRF-Token"),
        body: body && JSON.parse(body),
      });
      return answers.get(route)?.() ?? refusal(404, "x");
    }) as unknown as typeof fetch,
  });
});
afterEach(() => {
  cleanup();
  clearGuestSession();
  vi.clearAllMocks();
});

function setup() {
  const client = new QueryClient();
  client.setQueryData(["private", "jobs", GUEST, "saved"], "guest jobs");
  render(
    <QueryClientProvider client={client}>
      <AccountPanel />
    </QueryClientProvider>,
  );
  return { user: userEvent.setup(), client };
}
const cached = (client: QueryClient) =>
  client.getQueryData(["private", "jobs", GUEST, "saved"]);
const button = (name: string) => screen.getByRole("button", { name });
const password = () => screen.getByLabelText<HTMLInputElement>("Password");
async function fill(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Email"), EMAIL);
  await user.type(password(), PASSWORD);
}

it("signs up, says a password cannot be recovered and keeps the guest's pages", async () => {
  answers.set("POST /api/auth/register", () =>
    json(session(GUEST, EMAIL, "account-token")),
  );
  const { user, client } = setup();
  await screen.findByRole("heading", { name: "Create an account" });
  expect(password().autocomplete).toBe("new-password");
  const hint = document.getElementById(
    password().getAttribute("aria-describedby")!,
  );
  expect(hint?.textContent).toContain("can’t be recovered");
  await fill(user);
  await user.click(button("Create account"));
  expect(await screen.findByText(EMAIL)).toBeTruthy();
  expect(sent.at(-1)).toEqual({
    route: "POST /api/auth/register",
    csrf: "guest-token",
    body: { email: EMAIL, password: PASSWORD },
  });
  expect(cached(client)).toBe("guest jobs");
  expect(replace).not.toHaveBeenCalled();
  // The next write uses the new token, and logging out empties everything.
  await user.click(button("Log out"));
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
  expect(sent.at(-1)).toMatchObject({ csrf: "account-token" });
  expect(cached(client)).toBeUndefined();
});

it("logs in as another user and drops what the guest had on screen", async () => {
  answers.set("POST /api/auth/login", () =>
    json(session(ACCOUNT, EMAIL, "account-token")),
  );
  const cleared = vi.fn();
  window.addEventListener("rk:private-data-cleared", cleared);
  const { user, client } = setup();
  await user.click(
    await screen.findByRole("button", { name: "Log in instead" }),
  );
  expect(document.activeElement?.textContent).toBe("Log in");
  expect(password().autocomplete).toBe("current-password");
  await fill(user);
  await user.click(button("Log in"));
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/feed"));
  expect(cached(client)).toBeUndefined();
  expect(cleared).toHaveBeenCalledOnce();
  expect(client.getQueryData(["private", "session"])).toMatchObject({
    user: { id: ACCOUNT },
  });
  window.removeEventListener("rk:private-data-cleared", cleared);
});

it.each([
  [401, "Wrong email or password.", {}, "Wrong email or password."],
  [429, "rate_limited", { "Retry-After": "95" }, "Try again in 2 minutes"],
  [422, "", {}, "Check your email and password."],
  [503, "", {}, "Something went wrong."],
])(
  "keeps the form and the session after a %s",
  async (status, message, headers, shown) => {
    answers.set("POST /api/auth/login", () =>
      refusal(status, message, headers),
    );
    const { user, client } = setup();
    await user.click(
      await screen.findByRole("button", { name: "Log in instead" }),
    );
    await fill(user);
    await user.click(button("Log in"));
    expect((await screen.findByRole("alert")).textContent).toContain(shown);
    expect(password().value).toBe(PASSWORD);
    expect(cached(client)).toBe("guest jobs");
    expect(sent.filter((c) => c.route.endsWith("/guest"))).toHaveLength(1);
  },
);

it("starts over as a new guest after logging out", async () => {
  const client = new QueryClient();
  changeSession(client, session(ACCOUNT, EMAIL, "account-token"));
  changeSession(client, null);
  render(
    <QueryClientProvider client={client}>
      <AccountPanel />
    </QueryClientProvider>,
  );
  expect(
    await screen.findByRole("heading", { name: "Create an account" }),
  ).toBeTruthy();
  expect(sent.map((c) => c.route)).toEqual(["POST /api/auth/guest"]);
});
