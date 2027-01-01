// @vitest-environment happy-dom
import { signal } from "@preact/signals";
import { expect, test } from "vitest";
import { createLiveData, type LiveData } from "../../src/data/live.ts";
import { type Hours, SessionIndex } from "../../src/data/sessions.ts";
import { bar, closes, DAY, HOUR, OPEN, session } from "./build.ts";

const REGULAR = 15.5 * HOUR;
const rows = [session("2027-01-05", OPEN), session("2027-01-06", OPEN + DAY)];

const create = (hours: Hours = "all"): { data: LiveData; hours: ReturnType<typeof signal<Hours>> } => {
  const chosen = signal<Hours>(hours);
  const data = createLiveData(chosen);
  data.sessions.value = new SessionIndex(rows);
  return { data, hours: chosen };
};

const levels = (data: LiveData): Readonly<Record<string, readonly [number, number]>> =>
  Object.fromEntries(data.levels.value.map((level) => [level.name, [level.price, level.since]]));

test("longer bars grow with the five-minute bars", () => {
  const { data } = create();
  data.store.reset(closes(OPEN, [10, 12, 11, 15]), false);

  data.store.put([bar(OPEN + 900, 11, 19, 9, 18), bar(OPEN + 1200, 18, 18, 7, 8)]);

  expect(data.bars["15m"].bars).toEqual([bar(OPEN, 10, 13, 9, 11), bar(OPEN + 900, 11, 19, 7, 8)]);
  expect(data.bars["1h"].bars).toEqual([bar(OPEN, 10, 19, 7, 8)]);
});

test("a correction in the past rebuilds only what it touches and is announced from there", () => {
  const { data } = create();
  data.store.reset(closes(OPEN, [10, 12, 11, 15, 14, 13, 12]), false);
  const from: number[] = [];
  data.bars["15m"].subscribe({ onReset: () => from.push(-1), onBars: (index) => from.push(index) });

  data.store.put([bar(OPEN + 1200, 15, 40, 14, 14)]);

  expect(from).toEqual([1]);
  expect(data.bars["15m"].bars.map((item) => item.high)).toEqual([13, 40, 14]);
});

test("hours of the regular session start with the regular open", () => {
  const { data } = create("regular");
  data.store.reset(closes(OPEN + REGULAR - 600, Array.from({ length: 16 }, (_, index) => 100 + index)), false);

  expect(data.bars["5m"].bars[0]?.time).toBe(OPEN + REGULAR);
  expect(data.bars["1h"].bars.map((item) => item.time)).toEqual([OPEN + REGULAR, OPEN + REGULAR + 3600]);
});

test("the longer averages have the values of the side charts, also where the last hour of a session is short", () => {
  const { data } = create("regular");
  const opens = [OPEN, OPEN + DAY, OPEN + 2 * DAY];
  data.sessions.value = new SessionIndex(opens.map((open, index) => session(`2027-01-0${5 + index}`, open)));
  const prices = Array.from({ length: 23 * 12 }, (_, index) => 28_000 + ((index * 7) % 40));
  data.store.reset(opens.flatMap((open) => closes(open, prices)), false);

  const points = (frame: "15m" | "1h"): readonly (readonly [number, number])[] =>
    data.bars["5m"].bars.flatMap(({ time }, index) => {
      const value = data.higher[frame].at(index);
      return value === null ? [] : [[time, value] as const];
    });

  // Every session has seven hours, and the seventh ends after 45 minutes: the 20th and the 21st are the last two.
  const sixHours = OPEN + 2 * DAY + REGULAR + 6 * HOUR;
  const end = sixHours + 0.75 * HOUR;
  expect(points("1h")).toEqual([
    [sixHours - 300, data.averages["1h"].at(19)],
    [end - 300, data.averages["1h"].at(20)],
  ]);
  expect(points("15m").slice(-2)).toEqual([
    [end - 1200, data.averages["15m"].at(79)],
    [end - 300, data.averages["15m"].at(80)],
  ]);
});

test("yesterday and today are the two newest sessions", () => {
  const { data } = create();
  data.store.reset(
    [
      bar(OPEN, 100, 120, 95, 110),
      bar(OPEN + 300, 110, 120, 90, 105),
      bar(OPEN + DAY, 106, 108, 104, 107),
      bar(OPEN + DAY + 300, 107, 111, 104, 109),
    ],
    false,
  );

  expect(levels(data)).toEqual({
    yesterdayHigh: [120, OPEN],
    yesterdayLow: [90, OPEN + 300],
    yesterdayClose: [105, OPEN + 300],
    todayHigh: [111, OPEN + DAY + 300],
    todayLow: [104, OPEN + DAY],
    todayOpen: [106, OPEN + DAY],
  });
});

test("before the stock market opens a chart of the regular hours has no levels of today", () => {
  const { data } = create("regular");
  data.store.reset([bar(OPEN + REGULAR, 100, 120, 95, 110), bar(OPEN + DAY, 106, 130, 80, 107)], false);

  expect(Object.keys(levels(data))).toEqual(["yesterdayHigh", "yesterdayLow", "yesterdayClose"]);

  data.store.put([bar(OPEN + DAY + REGULAR, 107, 109, 101, 108)]);

  expect(levels(data)["todayHigh"]).toEqual([109, OPEN + DAY + REGULAR]);
});

test("switching the hours is a new chart with the same data", () => {
  const { data, hours } = create();
  data.store.reset([bar(OPEN, 1, 1, 1, 1), bar(OPEN + REGULAR, 2, 2, 2, 2)], false);
  const resets: boolean[] = [];
  data.bars["5m"].subscribe({ onReset: (keepView) => resets.push(keepView), onBars: () => {} });

  hours.value = "regular";
  data.store.put([bar(OPEN + REGULAR, 2, 5, 2, 5)]);

  expect(resets).toEqual([false]);
  expect(data.bars["5m"].bars).toEqual([bar(OPEN + REGULAR, 2, 5, 2, 5)]);

  hours.value = "all";

  expect(data.bars["5m"].bars).toHaveLength(2);
});

test("bars outside of the regular hours do not disturb a chart of the regular hours", () => {
  const { data } = create("regular");
  data.store.reset([bar(OPEN + REGULAR, 2, 2, 2, 2)], false);
  const heard: number[] = [];
  data.bars["5m"].subscribe({ onReset: () => heard.push(-1), onBars: (from) => heard.push(from) });

  data.store.put([bar(OPEN + DAY, 3, 3, 3, 3)]);

  expect(heard).toEqual([]);
  expect(data.lastBar.value?.close).toBe(3);
});

test("without bars there are no levels", () => {
  const { data } = create();

  expect(data.levels.value).toEqual([]);
  expect(data.lastBar.value).toBeNull();
});
