import { expect, test } from "vitest";
import { createGlide } from "../../src/chart/glide.ts";
import { bar } from "../data/build.ts";

const FRAME = 1000 / 60;
/** One tick is ten pixels high, unless a test says otherwise. */
const create = (options: { isOff?: () => boolean; pixels?: number } = {}): ReturnType<typeof createGlide> =>
  createGlide({ isOff: options.isOff ?? (() => false), pixels: (from, to) => Math.abs(to - from) * (options.pixels ?? 10) });

test("the close moves to a new price in about 80 ms and arrives exactly", () => {
  const glide = create();
  glide.next(bar(300, 10, 20, 0, 10), 0);
  const running = bar(300, 10, 20, 0, 14);

  const drawn = Array.from({ length: 8 }, (_, frame) => glide.next(running, 1000 + frame * FRAME));

  expect(drawn[0]).toBeGreaterThan(10);
  expect(drawn[0]).toBeLessThan(12);
  expect(drawn[4]).toBeGreaterThan(13.7);
  expect(drawn.at(-1)).toBe(14);
  expect(drawn).toEqual(drawn.toSorted((a, b) => a - b));
});

test("the speed does not depend on the display", () => {
  const [slow, fast] = [create(), create()];
  for (const glide of [slow, fast]) glide.next(bar(300, 0, 10, 0, 0), 0);
  const running = bar(300, 0, 10, 0, 10);

  slow.next(running, 1000);
  const after60 = slow.next(running, 1000 + 2 * FRAME);
  fast.next(running, 1000);
  for (const step of [1, 2, 3]) fast.next(running, 1000 + (step * FRAME) / 2);
  const after120 = fast.next(running, 1000 + 2 * FRAME);

  expect(after120).toBeCloseTo(after60, 6);
});

test("a price that changes on the way is followed from where the close is", () => {
  const glide = create();
  glide.next(bar(300, 0, 10, 0, 0), 0);
  const first = glide.next(bar(300, 0, 10, 0, 10), 100);
  const second = glide.next(bar(300, 0, 10, 0, 2), 100 + FRAME);

  expect(second).toBeLessThan(first);
  expect(second).toBeGreaterThan(2);
});

test("a new bar starts at its own price", () => {
  const glide = create();
  glide.next(bar(300, 10, 10, 10, 10), 0);

  expect(glide.next(bar(600, 30, 30, 30, 30), 16)).toBe(30);
});

test("the drawn close never leaves the bar, not even when a correction makes the bar shorter", () => {
  const glide = create();
  glide.next(bar(300, 10, 20, 10, 20), 0);

  expect(glide.next(bar(300, 10, 12, 10, 11), 100)).toBeLessThanOrEqual(12);
});

test("a movement nobody can see is not drawn", () => {
  const glide = create({ pixels: 0.1 });
  glide.next(bar(300, 10, 20, 0, 10), 0);

  expect(glide.next(bar(300, 10, 20, 0, 14), 100)).toBe(14);
});

test("without movement on the page the close jumps", () => {
  const glide = create({ isOff: () => true });
  glide.next(bar(300, 10, 20, 0, 10), 0);

  expect(glide.next(bar(300, 10, 20, 0, 14), 100)).toBe(14);
});

test("a frame that began before the last call does not move the close back", () => {
  const glide = create();
  glide.next(bar(300, 0, 10, 0, 0), 0);
  const first = glide.next(bar(300, 0, 10, 0, 10), 100.4);

  expect(glide.next(bar(300, 0, 10, 0, 10), 100.1)).toBe(first);
});

test("a jump forgets the way that was left", () => {
  const glide = create();
  glide.next(bar(300, 10, 20, 0, 10), 0);
  glide.next(bar(300, 10, 20, 0, 14), 100);

  glide.jump(bar(300, 10, 20, 0, 18));

  expect(glide.next(bar(300, 10, 20, 0, 18), 116)).toBe(18);
});

test("without a bar there is nothing to glide from", () => {
  const glide = create();
  glide.next(bar(300, 10, 20, 0, 10), 0);

  glide.jump(undefined);

  expect(glide.next(bar(300, 10, 20, 0, 14), 100)).toBe(14);
});
