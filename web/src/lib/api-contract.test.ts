import { describe, expect, expectTypeOf, it } from "vitest";
import fixture from "./__fixtures__/search-response.json";
import type {
  ChatRequest,
  DonePayload,
  ErrorPayload,
  JobResult,
  JobsPayload,
  TokenPayload,
  ToolStatusPayload,
} from "./api/types.gen";
import {
  zChatRequest,
  zDonePayload,
  zErrorPayload,
  zJobsPayload,
  zRecommendationsApiRecommendationsGetResponse,
  zSearchJobsApiJobsSearchGetResponse,
  zTokenPayload,
  zToolStatusPayload,
} from "./api/zod.gen";

describe("generated zod contract", () => {
  it("parses a FastAPI-serialised search response (Z and +05:30 timestamps, null posted_at)", () => {
    const parsed = zSearchJobsApiJobsSearchGetResponse.parse(fixture);
    expect(parsed.items).toHaveLength(2);
    expect(parsed.items[1].posted_at).toBeNull();
  });

  it("retains personalised evidence on feed cards", () => {
    const parsed = zRecommendationsApiRecommendationsGetResponse.parse(fixture);
    expect(parsed.items[0].fit_label).toBe("Good fit");
    expect(parsed.items[0].feature_contributions?.skill).toBe(0.1);
  });

  it("rejects a response with an unknown enum value", () => {
    const bad = structuredClone(fixture) as unknown as {
      items: { remote_type: string }[];
    };
    bad.items[0].remote_type = "moon";
    expect(() => zSearchJobsApiJobsSearchGetResponse.parse(bad)).toThrow();
  });
});

describe("generated chat stream contract", () => {
  const id = "0f8fad5b-d9cb-469f-a165-70867728950e";

  it("types every SSE event payload", () => {
    expectTypeOf<TokenPayload>().toEqualTypeOf<{ text: string }>();
    expectTypeOf<ToolStatusPayload["state"]>().toEqualTypeOf<
      "running" | "done" | "error"
    >();
    expectTypeOf<JobsPayload["items"]>().toEqualTypeOf<JobResult[]>();
    expectTypeOf<DonePayload>().toEqualTypeOf<{
      conversation_id: string;
      message_id: number;
      degraded: boolean;
    }>();
    expectTypeOf<ErrorPayload["code"]>().toEqualTypeOf<
      "llm_unavailable" | "rate_limited" | "internal" | "conversation_full"
    >();
    expectTypeOf<ChatRequest["turn_key"]>().toEqualTypeOf<string>();
  });

  it("parses each payload and rejects an unknown error code", () => {
    zTokenPayload.parse({ text: "Hi" });
    zToolStatusPayload.parse({
      tool: "search_jobs",
      state: "running",
      label: "Searching",
    });
    zJobsPayload.parse({ items: fixture.items });
    zDonePayload.parse({
      conversation_id: id,
      message_id: 7,
      degraded: false,
    });
    zErrorPayload.parse({ code: "llm_unavailable", message: "Unavailable" });
    expect(() =>
      zErrorPayload.parse({ code: "teapot", message: "no" }),
    ).toThrow();
  });

  it("bounds the request message", () => {
    zChatRequest.parse({ message: "a".repeat(2000), turn_key: id });
    expect(() =>
      zChatRequest.parse({ message: "a".repeat(2001), turn_key: id }),
    ).toThrow();
  });
});
