// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Average } from "../../src/data/averages.ts";
import type { Bar } from "../../src/data/types.ts";
import { bar, closes, OPEN } from "../data/build.ts";
import { at, flat, openScene, prices, type Scene, TICK } from "./scene.ts";
import { closeStage } from "./stage.ts";

let scene: Scene;
beforeEach(() => {
  scene = openScene();
});
afterEach(() => {
  // A chart that is left behind would go on listening to the page of the next test.
  if (scene.stage.root.children.length > 0) scene.dispose();
  closeStage();
});

const newest = (): Bar | undefined => scene.drawn().at(-1);
const lastAverage = (): number => (scene.average.data().at(-1) as { value: number }).value / TICK;

test("the chart starts with the bars that are there, as prices", () => {
  const { time, open, high, low, close } = scene.last();

  expect(scene.candles.data()).toHaveLength(100);
  expect(scene.candles.data().at(-1)).toEqual({ time, open: open * TICK, high: high * TICK, low: low * TICK, close: close * TICK });
  expect(scene.average.data()).toHaveLength(100);
});

test("the running candle glides to a new price and its ends always hold the close", () => {
  const last = scene.last();
  const target = { ...last, high: last.high + 40, close: last.high + 40 };

  scene.store.put([target]);
  const seen: (Bar | undefined)[] = [];
  for (let index = 0; index < 10; index += 1) {
    scene.stage.frame();
    seen.push(newest());
  }

  expect(seen[0]?.high).toBe(target.high);
  expect(seen[0]?.close).toBeGreaterThan(last.close);
  expect(seen[0]?.close).toBeLessThan(target.close);
  expect(seen.every((item) => item !== undefined && item.low <= item.close && item.close <= item.high)).toBe(true);
  expect(seen.at(-1)).toEqual(target);
});

test("while the close glides every frame is painted, and none when it has arrived", () => {
  const last = scene.last();

  scene.store.put([{ ...last, high: last.high + 40, close: last.high + 40 }]);
  const paints = Array.from({ length: 30 }, () => scene.stage.frame().length > 0);

  expect(paints.slice(0, 5)).toEqual([true, true, true, true, true]);
  // One more paint a quarter of a second later: the average.
  expect(paints.slice(10).filter(Boolean)).toHaveLength(1);
  expect(scene.stage.waiting()).toBe(0);
});

test("a bar that ends while its close is still on the way gets its last price", () => {
  const last = scene.last();
  const final = { ...last, high: last.high + 30, close: last.high + 30 };
  scene.store.put([final]);
  scene.stage.frame();
  expect(newest()?.close).toBeLessThan(final.close);

  scene.store.put([flat(200)]);
  scene.stage.frame();

  expect(scene.drawn().slice(-2)).toEqual([final, flat(200)]);
});

test("a last trade that comes in the same frame as the next bar is not lost", () => {
  const last = scene.last();
  const final = { ...last, close: last.low };

  scene.store.put([final]);
  scene.store.put([flat(200)]);
  scene.stage.frame();

  expect(scene.drawn().slice(-2)).toEqual([final, flat(200)]);
});

test("the average follows the price, finished bars at once and the running one a little later", () => {
  scene.store.put([flat(200)]);
  scene.stage.frame();
  const before = lastAverage();
  expect(scene.average.data()).toHaveLength(101);

  scene.store.put([bar(at(200), 28_000, 28_100, 28_000, 28_100)]);
  scene.stage.frame();
  scene.settle();

  expect(lastAverage()).toBeCloseTo(before + (100 * 2) / 21, 5);
});

test("the end of a longer average goes along with the newest bar and stays where its long bar ends", () => {
  const ends = (): readonly unknown[] => scene.higher.data().slice(-2).map(({ time }) => time);
  expect(ends()).toEqual([at(197), at(199)]); // the long bars begin with the bars 195 and 198

  const seen = [200, 201, 202, 203].map((index) => {
    scene.store.put([flat(index)]);
    scene.stage.frame();
    return ends();
  });

  expect(seen).toEqual([
    [at(197), at(200)],
    [at(200), at(201)],
    [at(200), at(202)],
    [at(200), at(203)],
  ]);
});

test("an average that is due just before a new candle is drawn waits for it", () => {
  const last = scene.last();
  for (const close of [last.high, last.low]) {
    scene.store.put([{ ...last, close }]);
    scene.stage.frame();
  }

  scene.store.put([flat(200)]);
  scene.stage.frame(300);

  expect(scene.average.data().map(({ time }) => time)).toEqual(scene.drawn().map(({ time }) => time));
  expect(newest()?.time).toBe(at(200));
});

test("a late trade of the bar that has just ended costs no more than a tick", () => {
  const last = scene.last();
  const running = bar(at(200), last.close, last.close + 2, last.close, last.close + 2);
  scene.store.put([running]);
  scene.settle();
  const values = new Average(scene.store);
  const update = vi.spyOn(scene.candles, "update");
  const replacements = [vi.spyOn(scene.candles, "setData"), vi.spyOn(scene.average, "setData")];

  const ended = { ...last, high: last.high + 6, close: last.high + 6 };
  scene.store.put([ended, running]);
  expect(update).not.toHaveBeenCalled();
  scene.stage.frame();

  for (const setData of replacements) expect(setData.mock.calls).toHaveLength(0);
  expect(scene.drawn().slice(-2)).toEqual([ended, running]);
  const ends = scene.average.data().slice(-2) as readonly { value: number }[];
  expect(ends.map(({ value }) => value / TICK)).toEqual([values.at(199), values.at(200)]);
});

test("a correction in the past changes only that bar while the newest one runs on", () => {
  const last = scene.last();
  const old = scene.store.bars.at(-30) ?? last;
  const others = (): readonly Bar[] => scene.drawn().filter((_, index) => index !== 70 && index !== 99);
  scene.store.put([{ ...last, high: last.high + 40, close: last.high + 40 }]);
  scene.stage.frame();
  const [view, rest] = [scene.picture(), others()];

  scene.store.put([{ ...old, high: old.high + 3 }]);
  scene.stage.frame();

  expect(scene.drawn()[70]).toEqual({ ...old, high: old.high + 3 });
  expect(others()).toEqual(rest);
  expect(scene.picture()).toEqual(view);
  scene.settle();
  expect(newest()).toEqual({ ...last, high: last.high + 40, close: last.high + 40 });
});

test.each([
  { chart: "the five-minute chart", isMain: true },
  { chart: "a longer chart", isMain: false },
])("bars that change their places are on $chart before anything is painted", ({ isMain }) => {
  scene.dispose();
  scene = openScene({ isMain });
  scene.store.put([flat(205)]);
  scene.stage.frame();
  // The other layers find a candle by the place of its bar.
  const isInPlace: boolean[] = [];
  scene.onPaint(() => isInPlace.push(scene.drawn().every(({ time }, index) => scene.bars.bars[index]?.time === time)));

  scene.point(300, 100); // the library plans a paint of its own, which comes before ours
  scene.store.put([flat(202)]);
  scene.stage.frame();

  expect(isInPlace).toEqual([true]);
});

test("a hidden page does nothing and jumps to the present when it is shown", () => {
  const last = scene.last();
  const update = vi.spyOn(scene.candles, "update");
  const setData = vi.spyOn(scene.candles, "setData");

  scene.stage.hide(true);
  scene.store.put([{ ...last, close: last.low }]);
  for (let index = 200; index < 230; index += 1) scene.store.put([bar(at(index), 28_000, 28_050, 28_000, 28_040)]);
  expect(update).not.toHaveBeenCalled();
  expect(setData).not.toHaveBeenCalled();
  expect(scene.stage.waiting()).toBe(0);

  scene.stage.hide(false);

  expect(scene.drawn()).toHaveLength(130);
  expect(scene.drawn()[99]?.close).toBe(last.low);
  expect(newest()?.close).toBe(28_040);
});

test("a write that was planned before the page was hidden waits until it is seen again", () => {
  scene.dispose();
  scene = openScene({ isMain: false });
  const last = scene.last();
  for (const close of [last.high, last.low]) scene.store.put([{ ...last, close }]);
  const setData = vi.spyOn(scene.candles, "setData");

  scene.stage.hide(true);
  scene.store.reset(closes(OPEN, prices(230)), true);
  scene.stage.frame(1000);
  expect(setData).not.toHaveBeenCalled();
  expect(vi.getTimerCount()).toBe(0);

  scene.stage.hide(false);
  expect(newest()).toEqual(scene.last());
});

test("a reconnect does not glide to the price that was missed", () => {
  scene.store.reset(closes(OPEN, [...prices(199), 28_400]), true);

  expect(newest()?.close).toBe(28_400);
});

test("a chart without bars waits for the first ones", () => {
  scene.store.reset([], false);
  scene.stage.frame();
  expect(scene.drawn()).toHaveLength(0);

  scene.store.put([bar(at(0), 28_000, 28_010, 27_990, 28_005)]);
  scene.stage.frame();
  scene.store.put([bar(at(0), 28_000, 28_020, 27_990, 28_020)]);
  scene.settle();

  expect(newest()).toEqual(bar(at(0), 28_000, 28_020, 27_990, 28_020));
});

test("the close jumps when the trader wants no movement", () => {
  scene.dispose();
  scene = openScene({ isStill: true });
  const last = scene.last();

  scene.store.put([{ ...last, high: last.high + 40, close: last.high + 40 }]);
  scene.stage.frame();

  expect(newest()?.close).toBe(last.high + 40);
});

test("the longer charts take a price at once and then at most four times a second", () => {
  scene.dispose();
  scene = openScene({ isMain: false });
  const last = scene.last();
  const update = vi.spyOn(scene.candles, "update");

  for (let index = 0; index < 60; index += 1) {
    scene.store.put([{ ...last, high: last.high + index, close: last.high + index }]);
    if (index === 0) expect(newest()?.close).toBe(last.high);
    scene.stage.frame(1000 / 60);
  }

  expect(update.mock.calls.length).toBeLessThanOrEqual(5);
  scene.settle();
  expect(newest()?.close).toBe(last.high + 59);
});

test("everybody who asked for it works in every paint, and a failure stops nobody", () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  let paints = 0;
  scene.onPaint(() => {
    throw new Error("broken");
  });
  const stop = scene.onPaint(() => (paints += 1));
  const next = (index: number): void => {
    scene.store.put([flat(index)]);
    scene.stage.frame();
  };

  next(200);
  next(201);
  expect(paints).toBe(2);
  expect(log).toHaveBeenCalledTimes(1);

  stop();
  next(202);
  expect(paints).toBe(2);
});

test("a closed chart leaves no listener and no timer", () => {
  const last = scene.last();
  scene.store.put([{ ...last, close: last.low }]);

  scene.dispose();
  const asked = vi.spyOn(scene.chart.timeScale(), "options");
  scene.store.put([{ ...last, close: last.high }]);
  scene.stage.hide(false);
  window.dispatchEvent(new Event("wheel"));

  expect(asked).not.toHaveBeenCalled();
  expect(scene.stage.waiting()).toBe(0);
  expect(vi.getTimerCount()).toBe(0);
});
