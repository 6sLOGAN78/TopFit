// @vitest-environment jsdom
// The real SDK, session interceptors and QueryClient against an in-memory API.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  focusManager,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";
import Profile from "@/app/profile/page";
import Chat from "@/app/chat/page";
import { PrivacyControls } from "@/components/search/settings-sheet";
import { client as apiClient } from "@/lib/api/client.gen";
import { zMemoryEffectView } from "@/lib/api/zod.gen";
import type { MemoryView, Preferences } from "@/lib/api/types.gen";
import { clearGuestSession } from "@/lib/session";
import { EFFECT_TEXT } from "./memories";

const replace = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  usePathname: () => "/profile",
}));

const OWNER = "0f8fad5b-d9cb-469f-a165-70867728950e";
const CID = "7c9e6679-7425-40de-944b-e07fc1f90ae7";

function memory(
  id: number,
  content: string,
  effects: MemoryView["effects"],
): MemoryView {
  return {
    id,
    content,
    effects,
    kind: "preference",
    created_at: "2026-12-20T10:00:00Z",
  };
}

/** `baseline` is what the user saved; memory effects are layered on it, as in the API. */
const server = {
  baseline: {} as Preferences,
  memories: [] as MemoryView[],
  calls: [] as { method: string; path: string; csrf: string | null }[],
  puts: [] as Preferences[],
  deleted: false,
  /** Status codes to answer the next calls to "METHOD /path" with. */
  failures: new Map<string, number[]>(),
  hold: null as Promise<void> | null,
};

function effective(): Preferences {
  const out: Record<string, unknown> = structuredClone(server.baseline);
  for (const { field, value } of server.memories.flatMap((m) => m.effects)) {
    if (field === "min_salary_inr_annual") out[field] = value;
    else {
      const list = (out[field] ?? []) as unknown[];
      out[field] = list.includes(value) ? list : [...list, value];
    }
  }
  return out;
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

async function api(request: Request): Promise<Response> {
  const path = new URL(request.url).pathname;
  const route = `${request.method} ${path}`;
  server.calls.push({
    method: request.method,
    path,
    csrf: request.headers.get("X-CSRF-Token"),
  });
  const status = server.failures.get(route)?.shift();
  if (status) return json({ error: { code: "x", message: "x" } }, status);
  if (route === "POST /api/auth/guest")
    return json({ user: { id: OWNER, is_guest: true }, csrf_token: "csrf" });
  if (route === "GET /api/memory") return json(server.memories);
  if (route === "GET /api/profile") return json({ preferences: effective() });
  if (route === "PUT /api/profile") {
    const { preferences } = (await request.json()) as {
      preferences: Preferences;
    };
    server.puts.push(preferences);
    Object.assign(server.baseline, preferences);
    return json({ preferences: effective() });
  }
  if (request.method === "DELETE" && path.startsWith("/api/memory/")) {
    await server.hold;
    const id = Number(path.split("/").at(-1));
    server.memories = server.memories.filter((m) => m.id !== id);
    return new Response(null, { status: 204 });
  }
  if (route === "DELETE /api/auth/account") {
    server.deleted = true;
    return new Response(null, { status: 204 });
  }
  if (route === "GET /api/conversations")
    return json(
      server.deleted
        ? []
        : [{ id: CID, title: "Old chat", updated_at: "2026-12-20T10:00:00Z" }],
    );
  if (route === `GET /api/conversations/${CID}`)
    return json({
      id: CID,
      title: "Old chat",
      created_at: "2026-12-20T10:00:00Z",
      updated_at: "2026-12-20T10:00:00Z",
      closed_job_ids: [],
      jobs: [],
      messages: [
        {
          id: 1,
          role: "user",
          status: "complete",
          content: "old private message",
          cited_job_ids: [],
          created_at: "2026-12-20T10:00:00Z",
        },
      ],
    });
  return json({}, 404);
}

const count = (method: string, path: string) =>
  server.calls.filter((c) => c.method === method && c.path.startsWith(path))
    .length;

beforeEach(() => {
  Object.assign(server, {
    baseline: { cities: ["Pune"] },
    memories: [
      memory(3, "No fintech", [
        { field: "exclude_industries", value: "fintech" },
      ]),
      memory(2, "At least 10 LPA", [
        { field: "min_salary_inr_annual", value: 1_000_000 },
      ]),
    ],
    calls: [],
    puts: [],
    deleted: false,
    failures: new Map(),
    hold: null,
  });
  apiClient.setConfig({
    baseUrl: window.location.origin,
    fetch: api as unknown as typeof fetch,
  });
});
afterEach(() => {
  cleanup();
  clearGuestSession();
  focusManager.setFocused(undefined);
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

function setup(node = <Profile />) {
  const client = new QueryClient();
  render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
  return { user: userEvent.setup(), client };
}
const button = (name: string) => screen.getByRole("button", { name });
const find = (name: string) => screen.findByRole("button", { name });
const field = (label: string) => screen.getByLabelText<HTMLInputElement>(label);
const dialog = () => screen.getByRole("dialog");
const confirm = (name = "Delete memory") =>
  within(dialog()).getByRole("button", { name });

it("shows a loading state, then each memory with effect, date and named delete", async () => {
  setup();
  expect(screen.getByText("Loading your profile")).toBeTruthy();
  expect(await find("Delete memory: No fintech")).toBeTruthy();
  expect(screen.queryByText("Loading your profile")).toBeNull();
  const rows = screen.getAllByRole("listitem");
  expect(rows[0].textContent).toContain("Excludes industry: fintech");
  expect(rows[0].textContent).toContain("20 Dec 2026");
  expect(rows[1].textContent).toContain("Minimum salary: ₹10 LPA");
  expect(field("Excluded industries").value).toBe("fintech");
  expect(screen.getByText("From your memories: fintech")).toBeTruthy();
  expect(screen.getByText("From your memories: ₹10 LPA")).toBeTruthy();
  expect(screen.queryByText(/From your memories: Pune/)).toBeNull();
});

it("renders memory text as text only", async () => {
  server.memories = [memory(1, "<img src=x onerror=alert(1)>", [])];
  const { client } = setup();
  expect(await screen.findByText("<img src=x onerror=alert(1)>")).toBeTruthy();
  expect(document.querySelector("img")).toBeNull();
  expect(screen.getByText("Does not change your preferences")).toBeTruthy();
  const keys = client
    .getQueryCache()
    .getAll()
    .map((q) => q.queryKey);
  expect(JSON.stringify(keys)).not.toContain("onerror");
  expect(server.calls.every((c) => !c.path.includes("img"))).toBe(true);
});

it("works for a guest with nothing saved", async () => {
  Object.assign(server, { baseline: {}, memories: [] });
  const { user } = setup();
  expect(await screen.findByText("No memories yet")).toBeTruthy();
  expect(
    screen.getByRole("link", { name: "Add a resume or profile details" }),
  ).toBeTruthy();
  await user.type(field("Cities"), "Delhi");
  await user.click(button("Save preferences"));
  expect(await screen.findByText("Preferences saved")).toBeTruthy();
  expect(server.puts).toEqual([{ cities: ["Delhi"] }]);
});

it("has a label for every preference field", () => {
  const fields = zMemoryEffectView.shape.field.options;
  expect(fields).toHaveLength(11);
  for (const name of fields) expect(EFFECT_TEXT[name].label).toBeTruthy();
});

it("saves only what was edited, so memory values never become saved ones", async () => {
  const { user } = setup();
  await find("Delete memory: No fintech");
  await user.type(field("Target roles"), "Backend");
  await user.click(button("Save preferences"));
  expect(await screen.findByText("Preferences saved")).toBeTruthy();
  expect(server.puts).toEqual([{ target_roles: ["Backend"] }]);
  expect(server.baseline).toEqual({
    cities: ["Pune"],
    target_roles: ["Backend"],
  });
});

it("keeps the values and offers Retry when a save fails", async () => {
  server.failures.set("PUT /api/profile", [500]);
  const { user } = setup();
  await find("Delete memory: No fintech");
  await user.type(field("Cities"), ", Delhi");
  await user.click(button("Save preferences"));
  await user.click(await find("Retry"));
  expect(await screen.findByText("Preferences saved")).toBeTruthy();
  expect(server.puts).toEqual([{ cities: ["Pune", "Delhi"] }]);
  expect(field("Cities").value).toBe("Pune, Delhi");
});

it("does not resurrect a value deleted elsewhere since the form loaded", async () => {
  const { user } = setup();
  await find("Delete memory: No fintech");
  await user.type(field("Excluded industries"), ", gaming");
  server.memories = server.memories.filter((m) => m.id !== 3);
  await user.click(button("Save preferences"));
  expect(await screen.findByText("Preferences saved")).toBeTruthy();
  expect(server.puts).toEqual([{ exclude_industries: ["gaming"] }]);
  expect(field("Excluded industries").value).toBe("gaming");
});

it("shows a memory added elsewhere and keeps unsaved edits", async () => {
  const { user } = setup();
  await find("Delete memory: No fintech");
  await user.type(field("Excluded industries"), ", gaming");
  await user.type(field("Cities"), ", Delhi");
  server.memories = [
    memory(4, "Python only", [{ field: "must_have_skills", value: "Python" }]),
    memory(5, "No adtech", [{ field: "exclude_industries", value: "adtech" }]),
    ...server.memories,
  ];
  focusManager.setFocused(false);
  focusManager.setFocused(true);
  await waitFor(() => expect(field("Must-have skills").value).toBe("Python"));
  expect(field("Excluded industries").value).toBe("adtech, fintech, gaming");
  expect(field("Cities").value).toBe("Pune, Delhi");
  expect(screen.getByText(/Your unsaved edits are kept/)).toBeTruthy();
});

it("names what will change, focuses Cancel and sends nothing on Cancel or Escape", async () => {
  const { user } = setup();
  const trigger = await find("Delete memory: No fintech");
  await user.click(trigger);
  expect(dialog().textContent).toContain("Delete this memory?");
  expect(dialog().textContent).toContain(
    "Your preferences will no longer exclude industry: fintech, unless you also saved it yourself.",
  );
  await waitFor(() => expect(document.activeElement).toBe(confirm("Cancel")));
  // Trapped: tabbing past either end stays inside.
  for (const shift of [false, false, false, true, true, true]) {
    await user.tab({ shift });
    await waitFor(() =>
      expect(dialog().contains(document.activeElement)).toBe(true),
    );
  }
  await user.click(confirm("Cancel"));
  await waitFor(() => expect(document.activeElement).toBe(trigger));
  await user.click(trigger);
  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await waitFor(() => expect(document.activeElement).toBe(trigger));
  expect(count("DELETE", "/api/memory")).toBe(0);
});

it("does not promise a change that another memory prevents", async () => {
  server.memories = [
    ...server.memories,
    memory(1, "Avoid fintech", [
      { field: "exclude_industries", value: "Fintech" },
    ]),
    memory(0, "Or 8 LPA", [{ field: "min_salary_inr_annual", value: 800_000 }]),
  ];
  const { user } = setup();
  await user.click(await find("Delete memory: No fintech"));
  expect(dialog().textContent).toContain(
    "Excludes industry: fintech stays, because another memory also sets it.",
  );
  expect(dialog().textContent).not.toContain("will no longer");
  await user.click(confirm("Cancel"));
  await user.click(button("Delete memory: At least 10 LPA"));
  expect(dialog().textContent).toContain("salary will not change");
});

it("deletes once, reverts the form, staleness-marks dependents and focuses the next row", async () => {
  let release = () => {};
  server.hold = new Promise<void>((resolve) => (release = resolve));
  const { user, client } = setup();
  const dependents = [
    ["private", "conversations", OWNER],
    ["private", "jobs", OWNER, "feed"],
    ["private", "jobs", OWNER, "saved"],
  ];
  for (const key of dependents) client.setQueryData(key, []);
  await user.click(await find("Delete memory: No fintech"));
  await user.dblClick(confirm());
  await user.click(confirm("Deleting…"));
  const gets = [count("GET", "/api/memory"), count("GET", "/api/profile")];
  release();
  await waitFor(() =>
    expect(document.activeElement).toBe(
      button("Delete memory: At least 10 LPA"),
    ),
  );
  expect(count("DELETE", "/api/memory/3")).toBe(1);
  expect(count("DELETE", "/api/memory")).toBe(1);
  expect(server.calls.find((c) => c.method === "DELETE")?.csrf).toBe("csrf");
  expect(screen.queryByText("No fintech")).toBeNull();
  for (const key of dependents)
    expect(client.getQueryState(key)?.isInvalidated).toBe(true);
  await waitFor(() => expect(field("Excluded industries").value).toBe(""));
  expect(count("GET", "/api/memory")).toBeGreaterThan(gets[0]);
  expect(count("GET", "/api/profile")).toBeGreaterThan(gets[1]);
  expect(screen.queryByText("From your memories: fintech")).toBeNull();
});

it("treats 404 as already deleted and focuses the heading after the last row", async () => {
  server.memories = [server.memories[0]];
  server.failures.set("DELETE /api/memory/3", [404]);
  const { user } = setup();
  await user.click(await find("Delete memory: No fintech"));
  server.memories = [];
  await user.click(confirm());
  expect(await screen.findByText("No memories yet")).toBeTruthy();
  await waitFor(() =>
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { name: "What I remember" }),
    ),
  );
  expect(screen.queryByRole("alert")).toBeNull();
});

it("keeps the row and focus in the dialog on failure, then retries", async () => {
  server.failures.set("DELETE /api/memory/3", [500]);
  const { user } = setup();
  await user.click(await find("Delete memory: No fintech"));
  await user.click(confirm());
  expect((await within(dialog()).findByRole("alert")).textContent).toContain(
    "Couldn’t delete this memory.",
  );
  expect(document.activeElement).toBe(confirm("Retry"));
  expect(screen.getAllByText("No fintech").length).toBeGreaterThan(0);
  await user.click(confirm("Retry"));
  await waitFor(() => expect(screen.queryByText("No fintech")).toBeNull());
});

it("offers Retry when the profile cannot load, and keeps data deletion", async () => {
  server.failures.set("GET /api/profile", [500]);
  const { user } = setup();
  const retry = await find("Retry");
  expect(button("Delete all my data")).toBeTruthy();
  await user.click(retry);
  expect(await find("Delete memory: No fintech")).toBeTruthy();
});

it("tabs from preferences to memory deletes to account deletion", async () => {
  const { user } = setup();
  await find("Delete memory: No fintech");
  const order = [
    field("Cities"),
    button("Save preferences"),
    button("Delete memory: No fintech"),
    button("Delete memory: At least 10 LPA"),
    button("Delete all my data"),
  ];
  const seen: Element[] = [];
  for (let i = 0; i < 80 && seen.at(-1) !== order.at(-1); i++) {
    await user.tab();
    const at = order.indexOf(document.activeElement as HTMLElement);
    if (at >= 0) seen.push(order[at]);
  }
  expect(seen).toEqual(order);
});

it("account deletion announces itself, clears the cache and empties the chat", async () => {
  const cleared = vi.fn();
  window.addEventListener("rk:private-data-cleared", cleared);
  const { user, client } = setup(
    <>
      <Chat />
      <PrivacyControls />
    </>,
  );
  await screen.findByRole("option", { name: "Old chat" });
  await user.selectOptions(
    screen.getByRole("combobox", { name: "Conversation" }),
    CID,
  );
  await screen.findByText("old private message");
  const message = screen.getByRole<HTMLTextAreaElement>("textbox", {
    name: "What kind of job are you looking for?",
  });
  await user.type(message, "secret plans");
  client.setQueryData(["private", "memory", OWNER], server.memories);
  await user.click(button("Delete all my data"));
  await user.type(screen.getByLabelText(/Type DELETE/), "DELETE");
  await user.click(button("Confirm deletion"));
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
  expect(cleared).toHaveBeenCalledOnce();
  expect(client.getQueryData(["private", "memory", OWNER])).toBeUndefined();
  expect(message.value).toBe("");
  expect(screen.queryByText("old private message")).toBeNull();
  await waitFor(() =>
    expect(screen.queryByRole("option", { name: "Old chat" })).toBeNull(),
  );
  window.removeEventListener("rk:private-data-cleared", cleared);
});

it("a failed account deletion announces nothing", async () => {
  server.failures.set("DELETE /api/auth/account", [500]);
  const cleared = vi.fn();
  window.addEventListener("rk:private-data-cleared", cleared);
  const { user } = setup(<PrivacyControls />);
  await user.click(button("Delete all my data"));
  await user.type(screen.getByLabelText(/Type DELETE/), "DELETE");
  await user.click(button("Confirm deletion"));
  await screen.findByRole("alert");
  expect(cleared).not.toHaveBeenCalled();
  window.removeEventListener("rk:private-data-cleared", cleared);
});
