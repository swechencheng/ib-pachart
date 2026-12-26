import { expect, test } from "vitest";
import { shapesOf } from "../../src/panel/candle_shape.ts";
import type { Bar } from "../../src/data/types.ts";

const bar = (open: number, high: number, low: number, close: number): Bar => ({ time: 0, open, high, low, close });

test("both bars stand on one scale, from the highest to the lowest price of the two", () => {
  const { final, running } = shapesOf({ final: bar(110, 140, 100, 130), running: bar(130, 150, 125, 145) });

  expect(running?.high).toBe(8);
  expect(final?.low).toBe(92);
  // 50 ticks on 84 %: 1.68 % for each one
  expect(final?.high).toBeCloseTo(8 + 10 * 1.68);
  expect(final?.bodyTop).toBeCloseTo(8 + 20 * 1.68);
  expect(final?.bodyHeight).toBeCloseTo(20 * 1.68);
  expect(running?.bodyTop).toBeCloseTo(8 + 5 * 1.68);
});

test("a rising bar and one that closes where it opened are up, a falling one is down", () => {
  const isUp = (open: number, close: number): boolean | undefined =>
    shapesOf({ final: bar(open, 20, 0, close), running: null }).final?.isUp;

  expect([isUp(5, 10), isUp(5, 5), isUp(10, 5)]).toEqual([true, true, false]);
});

test("a body without height is still drawn", () => {
  expect(shapesOf({ final: bar(10, 20, 0, 10), running: null }).final?.bodyHeight).toBeGreaterThan(0);
});

test("a single price stands in the middle, with its two labels apart", () => {
  const { final } = shapesOf({ final: bar(10, 10, 10, 10), running: null });

  expect(final?.high).toBe(50);
  expect(final?.low).toBe(50);
  expect((final?.lowLabel ?? 0) - (final?.highLabel ?? 0)).toBeCloseTo(20);
});

test("the labels stand beside high and low, as long as they do not touch each other", () => {
  const { final, running } = shapesOf({ final: bar(0, 100, 0, 50), running: bar(98, 100, 96, 97) });

  expect([final?.highLabel, final?.lowLabel]).toEqual([final?.high, final?.low]);
  const [top, bottom] = [running?.highLabel ?? 0, running?.lowLabel ?? 0];
  expect(bottom - top).toBeCloseTo(20);
  expect(top).toBeGreaterThanOrEqual(8);
});

test.each([
  ["around its middle", 48, [40, 60]],
  ["at the upper edge", 96, [8, 28]],
  ["at the lower edge", 0, [72, 92]],
])("the labels of a small bar stand %s, inside the picture", (_, low, places) => {
  const { running } = shapesOf({ final: bar(0, 100, 0, 50), running: bar(low, low + 4, low, low) });

  expect(running?.highLabel).toBeCloseTo(places[0] ?? 0);
  expect(running?.lowLabel).toBeCloseTo(places[1] ?? 0);
});

test("a bar that is not there has no shape and does not change the scale", () => {
  expect(shapesOf({ final: null, running: null })).toEqual({ final: null, running: null });
  expect(shapesOf({ final: bar(0, 100, 0, 50), running: null })).toMatchObject({ final: { high: 8, low: 92 }, running: null });
});
