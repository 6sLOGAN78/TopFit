// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { readSearchParams } from "@/lib/search-params";
import { ResultsList } from "./results-list";

const api = vi.hoisted(() => ({ session: vi.fn(), search: vi.fn() }));
vi.mock("@/lib/session", () => ({ guestSession: api.session }));
vi.mock("@/lib/api/@tanstack/react-query.gen", () => ({
  metaApiMetaGetOptions: () => ({
    queryKey: ["meta"],
    queryFn: async () => ({}),
  }),
  searchJobsApiJobsSearchGetInfiniteOptions: () => ({
    queryKey: [{ _id: "search" }],
    queryFn: api.search,
  }),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

function show() {
  const client = new QueryClient();
  api.search.mockResolvedValue({ items: [], next_cursor: null });
  render(
    <QueryClientProvider client={client}>
      <ResultsList
        state={readSearchParams(new URLSearchParams("q=python"))}
        onSearch={vi.fn()}
        onApply={vi.fn()}
      />
    </QueryClientProvider>,
  );
  return client;
}
it("waits for guest bootstrap and discards a prior owner on expiry", async () => {
  let resolve!: () => void;
  api.session.mockReturnValue(
    new Promise((done) => {
      resolve = () => done({ user: { id: "owner" } });
    }),
  );
  const client = show();
  expect(api.session).toHaveBeenCalledOnce();
  expect(api.search).not.toHaveBeenCalled();
  resolve();
  await screen.findByText("No open jobs match this search");
  expect(api.search.mock.calls[0][0].queryKey[0].tags).toEqual(["owner"]);
  await act(async () => {
    client.setQueryData(["private", "session"], null);
  });
  await vi.waitFor(() => expect(api.search).toHaveBeenCalledTimes(2));
  expect(api.search.mock.calls[1][0].queryKey[0].tags).toEqual(["anonymous"]);
});
it("still searches anonymously when bootstrap fails", async () => {
  api.session.mockRejectedValue(new Error());
  show();
  await screen.findByText("No open jobs match this search");
  expect(api.search.mock.calls[0][0].queryKey[0].tags).toEqual(["anonymous"]);
});
