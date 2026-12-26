import type { DrawingLabel } from "lightweight-charts-drawing";
import { expect, test } from "vitest";
import { labelText } from "../../src/draw/labels.ts";

const GRID = { tickSize: 0.25, decimals: 2 };
const label = (body: object): DrawingLabel => ({ text: "default", kind: "x", drawingId: "y", ...body }) as DrawingLabel;

test.each([
  [{ id: "fib-level", coeff: 1.5, price: 6912.37 }, "1.5  6912.25"],
  [{ id: "fib-level", coeff: 0, price: 6910 }, "0  6910.00"],
  [{ id: "price-range", change: 6.3 }, "+6.25, 25 ticks"],
  [{ id: "price-range", change: -0.25 }, "\u22120.25, 1 tick"],
  [{ id: "price-range", change: 0 }, "0.00, 0 ticks"],
  [{ id: "bars-range", bars: 1 }, "1 bar"],
  [{ id: "bars-range", bars: -12 }, "12 bars"],
  [{ id: "time-span", seconds: 300 }, "5 min"],
  [{ id: "time-span", seconds: -5700 }, "1 h 35 min"],
  [{ id: "time-span", seconds: 7200 }, "2 h"],
  [{ id: "time-span", seconds: 86_400 * 3 + 3600 }, "3 d 1 h"],
  [{ id: "time-span", seconds: 0 }, ""],
])("%j is written as %s", (body, text) => {
  expect(labelText(label(body), GRID)).toBe(text);
});

test("a text that is still empty shows no placeholder, its field is open anyway", () => {
  expect(labelText(label({ id: "caption", text: "Add text" }), GRID)).toBe("");
});

test("what has no words of ours keeps those of the library", () => {
  expect(labelText(label({ id: "stats-row", row: 0, parts: [] }), GRID)).toBeUndefined();
});
