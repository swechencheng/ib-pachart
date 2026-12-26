import { expect, test } from "vitest";
import { WindowBars } from "../../src/chart/window.ts";
import { BarStore } from "../../src/data/bars.ts";
import { bar, closes, OPEN } from "../data/build.ts";

const count = (length: number, first = 0): number[] => Array.from({ length }, (_, index) => first + index);
const at = (index: number): number => OPEN + index * 300;

/** `length` bars that close at 0, 1, 2 …, seen through a window of `size`. */
function create(length: number, size: number): { store: BarStore; window: WindowBars; heard: (number | string)[]; seen: () => number[] } {
  const store = new BarStore();
  store.reset(closes(OPEN, count(length)), false);
  const window = new WindowBars(store, size);
  const heard: (number | string)[] = [];
  window.subscribe({ onReset: (keepView) => heard.push(keepView ? "kept" : "new"), onBars: (from) => heard.push(from) });
  return { store, window, heard, seen: () => window.bars.map((item) => item.close) };
}

test("a chart starts with the newest bars", () => {
  const { window, seen } = create(10, 4);

  expect(seen()).toEqual([6, 7, 8, 9]);
  expect(window.start).toBe(6);
});

test("a chart with few bars shows them all", () => {
  const { window, seen } = create(3, 4);

  expect(seen()).toEqual([0, 1, 2]);
  expect(window.grow()).toBe(false);
});

test("new bars come in at the end and no old one leaves", () => {
  const { store, heard, seen } = create(10, 4);

  store.put([bar(at(9), 8, 20, 7, 19), bar(at(10), 19, 19, 19, 19)]);

  expect(seen()).toEqual([6, 7, 8, 19, 19]);
  expect(heard).toEqual([3]);
});

test("older bars come in portions until there are no more", () => {
  const { window, heard, seen } = create(10, 4);

  expect([window.grow(), seen()]).toEqual([true, count(8, 2)]);
  expect([window.grow(), seen()]).toEqual([true, count(10)]);
  expect(window.grow()).toBe(false);
  expect(heard).toEqual([0, 0]);
});

test("the old bars leave again, and only when there are any", () => {
  const { window, heard, seen } = create(10, 4);
  window.grow();

  window.shrink();
  window.shrink();

  expect(seen()).toEqual([6, 7, 8, 9]);
  expect(heard).toEqual([0, 0]);
});

test("a bar that is put in before the window changes its place, not its content", () => {
  const { store, window, seen } = create(10, 4);

  store.put([bar(at(1) + 60, 50, 50, 50, 50)]);

  expect(seen()).toEqual([6, 7, 8, 9]);
  expect(window.start).toBe(7);
});

test("another series starts with the newest bars", () => {
  const { store, window, heard, seen } = create(10, 4);
  window.grow();

  store.reset(closes(OPEN, count(6, 100)), false);

  expect(seen()).toEqual(count(4, 102));
  expect(heard).toEqual([0, "new"]);
});

test("the old bars a trader has scrolled to survive a reconnect", () => {
  const { store, window, heard, seen } = create(10, 4);
  window.grow();

  store.reset(closes(OPEN, count(12)), true);

  expect(seen()).toEqual(count(10, 2));
  expect(heard).toEqual([0, "kept"]);
});

test("what the server has dropped meanwhile is gone after a reconnect, the rest stays", () => {
  const { store, window, seen } = create(6, 4);
  window.grow();

  store.reset(closes(at(1), count(8, 1)), true);

  expect(seen()).toEqual(count(8, 1));
});

test("the first bars of an empty chart are a new content from its start", () => {
  const { store, heard, seen } = create(0, 4);

  store.put(closes(OPEN, count(6)));

  expect(seen()).toEqual(count(4, 2));
  expect(heard).toEqual([0]);
});

test("a closed chart hears nothing more", () => {
  const { store, window, heard } = create(10, 4);

  window.dispose();
  store.put([bar(at(10), 1, 1, 1, 1)]);

  expect(heard).toEqual([]);
});
