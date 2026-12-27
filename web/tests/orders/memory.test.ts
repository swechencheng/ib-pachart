// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { Places } from "../../src/orders/layout.ts";
import { createMemory, type Memory } from "../../src/orders/memory.ts";

const CHIP = 22;
let memory: Memory;

beforeEach(() => {
  vi.useFakeTimers();
  memory = createMemory();
});
afterEach(() => void vi.useRealTimers());

const placesOf = (ys: Readonly<Record<string, number>>): Places =>
  new Map(Object.entries(ys).map(([key, y]) => [key, { lineY: y, y, side: 1, edge: null, isApart: false, isAboveLast: false }]));

describe("another chip was there a moment ago", () => {
  test("when it has gone, wherever it was hit", () => {
    memory.note(placesOf({ a: 100, b: 124 }), placesOf({ b: 100 }));

    expect([89, 100, 111].map((y) => memory.hadOther("b", y, CHIP))).toEqual([true, true, true]);
    expect([88, 112].map((y) => memory.hadOther("b", y, CHIP))).toEqual([false, false]);
  });

  test("when it has moved away", () => {
    memory.note(placesOf({ a: 100, b: 124 }), placesOf({ a: 124, b: 100 }));

    expect(memory.hadOther("b", 100, CHIP)).toBe(true);
    expect(memory.hadOther("a", 124, CHIP)).toBe(true);
  });

  test("also after further paints, until the moment is over", () => {
    memory.note(placesOf({ a: 100, b: 124 }), placesOf({ b: 100 }));
    vi.advanceTimersByTime(300);
    memory.note(placesOf({ b: 100 }), placesOf({ b: 103 }));

    expect(memory.hadOther("b", 100, CHIP)).toBe(true);
    vi.advanceTimersByTime(100);
    expect(memory.hadOther("b", 100, CHIP)).toBe(false);
  });
});

describe("no other chip was there", () => {
  test("when this one only follows its line", () => {
    memory.note(placesOf({ a: 100 }), placesOf({ a: 104 }));

    expect(memory.hadOther("a", 100, CHIP)).toBe(false);
  });

  test("when the others have stayed where they are, even below this one", () => {
    const places = placesOf({ a: 100, b: 105 });
    memory.note(places, places);

    expect(memory.hadOther("b", 100, CHIP)).toBe(false);
  });
});
