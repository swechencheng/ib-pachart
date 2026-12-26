// @vitest-environment happy-dom
import { afterEach, expect, test, vi } from "vitest";
import { FIGURES } from "../../src/theme.ts";

afterEach(() => {
  vi.restoreAllMocks();
  vi.resetModules();
});

/** The module keeps its canvas, so each test takes a new one. */
const load = () => import("../../src/draw/measure.ts");

test("the width of numbers is measured in the font in which they are painted", async () => {
  const context = { font: "", measureText: (words: string) => ({ width: words.length * 5 }) };
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context as never);
  const { figuresWidth } = await load();

  expect(figuresWidth("6910.00", 12)).toBe(35);
  expect(context.font).toBe(`12px ${FIGURES}`);
});

test("without a canvas the width is a guess that is not too small", async () => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  const { figuresWidth } = await load();

  expect(figuresWidth("6910.00", 12)).toBeGreaterThan(30);
  expect(figuresWidth("6910.00", 24)).toBe(2 * figuresWidth("6910.00", 12));
});
