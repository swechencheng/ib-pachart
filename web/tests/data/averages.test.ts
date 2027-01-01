import { expect, test } from "vitest";
import { Average } from "../../src/data/averages.ts";
import { BarStore } from "../../src/data/bars.ts";
import { closes, higherAverage, OPEN } from "./build.ts";

const prices = Array.from({ length: 130 }, (_, index) => 1000 + Math.round(40 * Math.sin(index / 7)) + index);

/** The textbook definition: mean of the first 20 closes, then 2/21 of the way to every new close. */
const textbook = (values: readonly number[]): readonly (number | null)[] => {
  let average = 0;
  return values.map((value, index) => {
    if (index < 19) return null;
    average = index === 19 ? values.slice(0, 20).reduce((a, b) => a + b) / 20 : average + ((value - average) * 2) / 21;
    return average;
  });
};

const all = (line: { at(index: number): number | null }, count: number): readonly (number | null)[] =>
  Array.from({ length: count }, (_, index) => line.at(index));

const expectClose = (actual: readonly (number | null)[], wanted: readonly (number | null)[]): void => {
  expect(actual.map((value) => value === null)).toEqual(wanted.map((value) => value === null));
  actual.forEach((value, index) => expect(value ?? 0).toBeCloseTo(wanted[index] ?? 0, 6));
};

test("the average follows the textbook, whether it is fed at once or bar by bar", () => {
  const bars = closes(OPEN, prices);
  const store = new BarStore();
  const fed = new Average(store);
  store.reset(bars.slice(0, 5), false);
  for (const bar of bars.slice(5)) {
    store.put([{ ...bar, close: bar.close - 7 }]);
    store.put([bar]);
  }
  const whole = new BarStore();
  whole.reset(bars, false);

  expectClose(all(fed, prices.length), textbook(prices));
  expectClose(all(new Average(whole), prices.length), textbook(prices));
});

test("a corrected close in the past changes everything after it", () => {
  const store = new BarStore();
  store.reset(closes(OPEN, prices), false);
  const average = new Average(store);
  const corrected = prices.map((price, index) => (index === 40 ? price + 30 : price));

  store.put([closes(OPEN, corrected)[40] ?? { time: 0, open: 0, high: 0, low: 0, close: 0 }]);

  expectClose(all(average, prices.length), textbook(corrected));
});

test("there is no value outside of the bars", () => {
  const store = new BarStore();
  store.reset(closes(OPEN, prices), false);
  const average = new Average(store);

  expect([average.at(-1), average.at(18), average.at(prices.length)]).toEqual([null, null, null]);
});

/** What the longer chart shows after so many bars, when each of its own is three of them. */
const shownAfter = (count: number): number | null =>
  textbook(prices.slice(0, count).filter((_, index) => index % 3 === 2 || index === count - 1)).at(-1) ?? null;

test("the higher average has the values of the longer chart, each at the last bar of its long bar", () => {
  const store = new BarStore();
  const higher = higherAverage(store);
  store.reset(closes(OPEN, prices.slice(0, 129)), false);

  expectClose(all(higher, 129), Array.from({ length: 129 }, (_, index) => (index % 3 === 2 ? shownAfter(index + 1) : null)));
});

test("while a long bar runs the higher average ends at the newest bar, with the value of now", () => {
  const store = new BarStore();
  const higher = higherAverage(store);
  const ends = (): readonly (number | null)[] => [125, 126, 127].map((index) => higher.at(index));

  store.reset(closes(OPEN, prices.slice(0, 127)), false);
  expectClose(ends(), [shownAfter(126), shownAfter(127), null]);

  store.put(closes(OPEN, prices).slice(127, 128));
  expectClose(ends(), [shownAfter(126), null, shownAfter(128)]);
});

test("a long bar that a break cuts short has its value at the last bar it got", () => {
  const store = new BarStore();
  const higher = higherAverage(store);
  store.reset(closes(OPEN, prices).filter((_, index) => index !== 100 && index !== 101), false);

  expectClose([98, 99, 100, 101].map((index) => higher.at(index)), [shownAfter(99), shownAfter(100), null, null]);
});
