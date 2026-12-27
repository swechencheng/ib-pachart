import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { reportOnce } from "../../src/net/report.ts";

beforeEach(() => {
  vi.spyOn(console, "error").mockReturnValue(undefined);
});

afterEach(() => {
  vi.restoreAllMocks();
});

test("an error that comes with every price is written down once", () => {
  const error = new Error("no such bar");

  reportOnce("a chart cannot follow", error);
  reportOnce("a chart cannot follow", new Error("no such bar"));

  expect(vi.mocked(console.error).mock.calls).toEqual([["a chart cannot follow", error]]);
});

test("another error, or the same one elsewhere, is written down as well", () => {
  reportOnce("one part", new Error("broken"));
  reportOnce("one part", new Error("bent"));
  reportOnce("another part", new Error("broken"));

  expect(console.error).toHaveBeenCalledTimes(3);
});
