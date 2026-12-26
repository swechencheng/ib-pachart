import { expect, test } from "vitest";
import { BarStore, indexAt, unpackBars } from "../../src/data/bars.ts";
import { bar } from "./build.ts";

test("packed bars become whole again", () => {
  const bars = unpackBars({ t: [10, 1, 3], o: [100, 1, -2], h: [2, 0, 1], l: [1, 0, 3], c: [4, -5, 0] });

  expect(bars).toEqual([
    bar(3000, 100, 106, 99, 104),
    bar(3300, 105, 105, 100, 100),
    bar(4200, 98, 99, 95, 98),
  ]);
});

test("columns of different length are refused instead of guessed", () => {
  expect(() => unpackBars({ t: [10, 1], o: [100], h: [2, 0], l: [1, 0], c: [4, 0] })).toThrow("equally long");
});

test("no bars are no error", () => {
  expect(unpackBars({ t: [], o: [], h: [], l: [], c: [] })).toEqual([]);
});

const heard = (store: BarStore): string[] => {
  const log: string[] = [];
  store.subscribe({ onReset: (keepView) => log.push(`reset ${keepView}`), onBars: (from) => log.push(`from ${from}`) });
  return log;
};

test("the running bar is replaced and the next one is added", () => {
  const store = new BarStore();
  const log = heard(store);
  store.reset([bar(300, 1, 2, 0, 1), bar(600, 1, 1, 1, 1)], false);

  store.put([bar(600, 1, 3, 1, 3)]);
  store.put([bar(600, 1, 3, 1, 2), bar(900, 2, 2, 2, 2)]);

  expect(store.bars.map((item) => item.close)).toEqual([1, 2, 2]);
  expect(log).toEqual(["reset false", "from 1", "from 1"]);
});

test("a correction in the past keeps the bars after it and fills a hole", () => {
  const store = new BarStore();
  store.reset([bar(300, 1, 1, 1, 1), bar(900, 3, 3, 3, 3), bar(1200, 4, 4, 4, 4)], false);

  store.put([bar(300, 1, 9, 1, 1), bar(600, 2, 2, 2, 2)]);

  expect(store.bars.map((item) => [item.time, item.high])).toEqual([[300, 9], [600, 2], [900, 3], [1200, 4]]);
});

test("nothing to put tells nobody", () => {
  const store = new BarStore();
  const log = heard(store);

  store.put([]);

  expect(log).toEqual([]);
});

test("a listener that left hears nothing more", () => {
  const store = new BarStore();
  const log: number[] = [];
  store.subscribe({ onReset: () => log.push(-1), onBars: (from) => log.push(from) })();

  store.reset([], false);

  expect(log).toEqual([]);
});

test("indexAt finds the first bar at or after a time", () => {
  const bars = [bar(300, 1, 1, 1, 1), bar(600, 1, 1, 1, 1), bar(1200, 1, 1, 1, 1)];

  expect([0, 300, 301, 600, 900, 1200, 1500].map((time) => indexAt(bars, time))).toEqual([0, 0, 1, 1, 2, 2, 3]);
});
