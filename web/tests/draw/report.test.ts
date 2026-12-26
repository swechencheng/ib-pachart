import { afterEach, expect, test, vi } from "vitest";
import { createReport } from "../../src/draw/report.ts";

afterEach(() => vi.restoreAllMocks());

test("a failure that comes with every frame is written down once", () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
  const report = createReport();

  report("painting", new Error("first"));
  report("painting", new Error("second"));
  report("a drag", new Error("third"));

  expect(log.mock.calls.map(([text]) => text)).toEqual(["drawings: painting failed", "drawings: a drag failed"]);
});
