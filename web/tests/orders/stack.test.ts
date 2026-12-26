import { expect, test } from "vitest";
import { type Block, stack } from "../../src/orders/stack.ts";

const HEIGHT = 20;
const STEP = 22; // a block and the gap to the next one

const block = (key: string, y: number, values: Partial<Block> = {}): Block => ({
  key,
  y,
  height: HEIGHT,
  up: 1,
  down: 1,
  ...values,
});

const places = (blocks: readonly Block[], top = 0, bottom = 600): number[] => {
  const result = stack(blocks, top, bottom);
  return blocks.map(({ key }) => Math.round((result.get(key) ?? Number.NaN) * 100) / 100);
};

test("blocks with enough room lie where they want to be", () => {
  expect(places([block("a", 100), block("b", 130), block("c", 300)])).toEqual([100, 130, 300]);
});

test("two blocks at one place make room for each other in equal parts", () => {
  expect(places([block("a", 100), block("b", 100)])).toEqual([100 - STEP / 2, 100 + STEP / 2]);
});

test("a block that is pushed pushes the next one", () => {
  expect(places([block("a", 100), block("b", 102), block("c", 130)])).toEqual([88.67, 110.67, 132.67]);
});

test("a block that costs more on one side gives way on the other", () => {
  const downwards = { up: 1000, down: 1 };

  const [first = 0, second = 0] = places([block("a", 100, downwards), block("b", 100, downwards)]);

  expect(first).toBeCloseTo(100, 1);
  expect(second).toBeCloseTo(100 + STEP, 1);
});

test("a heavy block stays and the others go around it", () => {
  const heavy = { up: 1e6, down: 1e6 };

  const [above = 0, middle = 0, below = 0] = places([block("a", 95), block("b", 100, heavy), block("c", 101)]);

  expect(above).toBeCloseTo(100 - STEP, 2);
  expect(middle).toBeCloseTo(100, 2);
  expect(below).toBeCloseTo(100 + STEP, 2);
});

test("nothing leaves the range, and the order is kept at its ends", () => {
  expect(places([block("a", -300), block("b", -120), block("c", 5)], 0, 200)).toEqual([10, 32, 54]);
  expect(places([block("a", 195), block("b", 400), block("c", 900)], 0, 200)).toEqual([146, 168, 190]);
});

test("blocks of different height keep the same gap", () => {
  expect(places([block("a", 100, { height: 30 }), block("b", 100, { height: 10 })])).toEqual([89, 111]);
});

test("when there is not enough room for all of them they overlap evenly inside the range", () => {
  expect(places([block("a", 10), block("b", 20), block("c", 30)], 0, 40)).toEqual([10, 20, 30]);
});

test("a single block larger than the range lies in its middle", () => {
  expect(places([block("a", 100)], 0, 10)).toEqual([5]);
});

test("no blocks need no places", () => {
  expect(stack([], 0, 100).size).toBe(0);
});

test("a small move never makes the others jump", () => {
  const at = (y: number): number[] => places([block("a", 100), block("b", y), block("c", 126)]);

  for (let y = 100; y < 126; y += 0.5) {
    const [before, after] = [at(y), at(y + 0.5)];
    before.forEach((place, index) => expect(Math.abs(place - (after[index] ?? 0))).toBeLessThan(0.52));
  }
});
