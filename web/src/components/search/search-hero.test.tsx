// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { act } from "react";
import { hydrateRoot, type Root } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { metaApiMetaGetOptions } from "@/lib/api/@tanstack/react-query.gen";
import { SearchHero } from "./search-hero";

let root: Root | undefined;
afterEach(() => {
  act(() => root?.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

it("hydrates cleanly when the header has already loaded the job count", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
  const hero = (client: QueryClient) => (
    <QueryClientProvider client={client}>
      <SearchHero onSearch={() => {}} />
    </QueryClientProvider>
  );
  const container = document.body.appendChild(document.createElement("div"));
  container.innerHTML = renderToString(hero(new QueryClient()));

  const client = new QueryClient({
    defaultOptions: { queries: { staleTime: Infinity } },
  });
  client.setQueryData(metaApiMetaGetOptions().queryKey, {
    active_jobs: 1234,
    cities: [],
    parse_models: ["haiku"],
  });
  const onRecoverableError = vi.fn();
  await act(async () => {
    root = hydrateRoot(container, hero(client), { onRecoverableError });
  });

  expect(onRecoverableError).not.toHaveBeenCalled();
  expect(container.textContent).toContain("1,234 open jobs");
});
