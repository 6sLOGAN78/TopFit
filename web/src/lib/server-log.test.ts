import { expect, it, vi } from "vitest";
import { describeError, hideErrorMessages } from "./server-log";

const SECRET =
  "resume of user@example.com\n    at Acme (2021)\n    at /x/cv.js:1:2";

it("keeps the type, digest and frames but not the message or cause", () => {
  const error = Object.assign(
    new TypeError(SECRET, { cause: new Error("private cause") }),
    { digest: "1190851907" },
  );
  const text = describeError(error);
  expect(text).toMatch(/^TypeError \(digest 1190851907\)\n\s+at /);
  expect(text).toContain("server-log.test.ts");
  expect(text).not.toMatch(/resume|example\.com|Acme|cv\.js|private cause/);
});

it("does not trust a name or digest that holds free text", () => {
  const error = Object.assign(new Error("m"), {
    name: "user@example.com wrote",
    digest: "user@example.com wrote",
  });
  expect(describeError(error)).not.toContain("example.com");
  expect(describeError(error)).toMatch(/^Error\n/);
});

it("cleans errors passed to the console and leaves other arguments alone", () => {
  const error = vi.fn();
  const target = { error, warn: vi.fn() };
  hideErrorMessages(target);
  target.error("⨯", new Error(SECRET), 3);
  expect(error).toHaveBeenCalledWith("⨯", expect.stringMatching(/^Error\n/), 3);
  expect(JSON.stringify(error.mock.calls)).not.toContain("resume");
});
