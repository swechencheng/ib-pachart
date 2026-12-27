// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { Places } from "../../src/orders/layout.ts";
import { createMemory, type Memory } from "../../src/orders/memory.ts";
import type { Row } from "../../src/orders/rows.ts";

const CHIP = 22;
let memory: Memory;

beforeEach(() => {
  vi.useFakeTimers();
  memory = createMemory();
});
afterEach(() => void vi.useRealTimers());

/** The chart is painted with these chips at these heights. */
function paint(ys: Readonly<Record<string, number>>, kinds: Readonly<Record<string, Row["kind"]>> = {}): void {
  const places: Places = new Map(
    Object.entries(ys).map(([key, y]) => [key, { lineY: y, y, side: 1, edge: null, isApart: false, isAboveLast: false }]),
  );
  memory.note(
    Object.keys(ys).map((key) => ({ key, kind: kinds[key] ?? "order" })),
    places,
  );
}

describe("another chip was there a moment ago", () => {
  test("when it has gone, wherever it was hit", () => {
    paint({ a: 100, b: 124 });
    paint({ b: 100 });

    expect([89, 100, 111].map((y) => memory.hadOther("b", y, CHIP))).toEqual([true, true, true]);
    expect([88, 112].map((y) => memory.hadOther("b", y, CHIP))).toEqual([false, false]);
  });

  test("when it has moved away", () => {
    paint({ a: 100, b: 124 });
    paint({ a: 124, b: 100 });

    expect(memory.hadOther("b", 100, CHIP)).toBe(true);
    expect(memory.hadOther("a", 124, CHIP)).toBe(true);
  });

  test("also after further paints, until the moment is over", () => {
    paint({ a: 100, b: 124 });
    paint({ b: 100 });
    vi.advanceTimersByTime(300);
    paint({ b: 103 });

    expect(memory.hadOther("b", 100, CHIP)).toBe(true);
    vi.advanceTimersByTime(100);
    expect(memory.hadOther("b", 100, CHIP)).toBe(false);
  });
});

describe("no other chip was there", () => {
  test("when this one only follows its line", () => {
    paint({ a: 100 });
    paint({ a: 104 });

    expect(memory.hadOther("a", 100, CHIP)).toBe(false);
  });

  test("when the others have stayed where they are, even below this one", () => {
    paint({ a: 100, b: 105 });
    paint({ a: 100, b: 105 });

    expect(memory.hadOther("b", 100, CHIP)).toBe(false);
  });

  test("when it was one that nobody can press: an order takes the place of its preview", () => {
    paint({ preview: 100, position: 200 }, { preview: "preview", position: "position" });
    paint({ order: 100, stop: 200 });

    expect(memory.hadOther("order", 100, CHIP)).toBe(false);
    expect(memory.hadOther("stop", 200, CHIP)).toBe(false);
  });
});
