import { afterEach, expect, test, vi } from "vitest";
import { guarded } from "../../src/chart/guard.ts";

afterEach(() => vi.restoreAllMocks());

test("a part that fails says so once and does not stop the others", () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  const failing = guarded("the levels", () => {
    throw new Error("no price");
  });

  expect(() => {
    failing();
    failing();
  }).not.toThrow();

  expect(log).toHaveBeenCalledTimes(1);
  expect(String(log.mock.calls[0]?.[0])).toContain("the levels");
});

test("what works gets its arguments and says nothing", () => {
  const log = vi.spyOn(console, "error");
  const seen: number[] = [];

  guarded("sum", (a: number, b: number) => void seen.push(a + b))(1, 2);

  expect(seen).toEqual([3]);
  expect(log).not.toHaveBeenCalled();
});
