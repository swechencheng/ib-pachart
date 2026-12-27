// @vitest-environment happy-dom
import type { CandlestickData, Time } from "lightweight-charts";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { measuresOf } from "../../src/chart/look.ts";
import { Average } from "../../src/data/averages.ts";
import type { Bar } from "../../src/data/types.ts";
import { bar, closes, OPEN } from "../data/build.ts";
import { at, openScene, prices, type Scene, TICK } from "./scene.ts";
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

/** What there is beside the newest candle when the trader follows the market. */
const ROOM = measuresOf({ isMain: true, isPhone: false }).room;

const drawn = (): readonly CandlestickData<Time>[] => scene.candles.data() as readonly CandlestickData<Time>[];
const newest = (): Pick<Bar, "time" | "open" | "high" | "low" | "close"> => {
  const { time, open: first, high, low, close } = drawn().at(-1) ?? { time: 0, open: 0, high: 0, low: 0, close: 0 };
  return bar(Number(time), first / TICK, high / TICK, low / TICK, close / TICK);
};
const lastAverage = (): number => (scene.average.data().at(-1) as { value: number }).value / TICK;
/** The time of the bar in the middle of the picture and where it is. */
const picture = (): readonly [unknown, number | null] => {
  const index = scene.chart.timeScale().coordinateToLogical(300);
  if (index === null) throw new Error("no bars");
  return [scene.candles.dataByIndex(index)?.time, scene.chart.timeScale().logicalToCoordinate(index)];
};
const lookBack = (bars: number): void => scene.chart.timeScale().scrollToPosition(-bars, false);

test("the chart starts with the bars that are there, as prices", () => {
  expect(drawn()).toHaveLength(100);
  expect(newest()).toEqual(scene.store.bars.at(-1));
  expect(scene.average.data()).toHaveLength(100);
});

test("the running candle glides to a new price and its ends always hold the close", () => {
  const last = scene.last();
  const target = { ...last, high: last.high + 40, close: last.high + 40 };

  scene.store.put([target]);
  const seen: Bar[] = [];
  for (let index = 0; index < 10; index += 1) {
    scene.stage.frame();
    seen.push(newest());
  }

  expect(seen[0]?.high).toBe(target.high);
  expect(seen[0]?.close).toBeGreaterThan(last.close);
  expect(seen[0]?.close).toBeLessThan(target.close);
  expect(seen.every((item) => item.low <= item.close && item.close <= item.high)).toBe(true);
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

test("a finished bar keeps its last price although the next one begins in the same frame", () => {
  const last = scene.last();
  const final = { ...last, high: last.high + 30, close: last.high + 30 };

  scene.store.put([final]);
  scene.stage.frame();
  scene.store.put([{ ...final, close: final.close - 9 }]);
  scene.store.put([bar(at(200), final.close, final.close, final.close, final.close)]);
  scene.stage.frame();

  expect(drawn().at(-2)?.close).toBe((final.close - 9) * TICK);
  expect(newest()).toEqual(bar(at(200), final.close, final.close, final.close, final.close));
});

test("the average follows the price, finished bars at once and the running one a little later", () => {
  scene.store.put([bar(at(200), 28_000, 28_000, 28_000, 28_000)]);
  scene.stage.frame();
  const before = lastAverage();
  expect(scene.average.data()).toHaveLength(101);

  scene.store.put([bar(at(200), 28_000, 28_100, 28_000, 28_100)]);
  scene.stage.frame();
  scene.settle();

  expect(lastAverage()).toBeCloseTo(before + (100 * 2) / 21, 5);
});

test("an average that is due just before a new candle is drawn waits for it", () => {
  const last = scene.last();
  for (const close of [last.high, last.low]) {
    scene.store.put([{ ...last, close }]);
    scene.stage.frame();
  }

  scene.store.put([bar(at(200), 28_000, 28_000, 28_000, 28_000)]);
  scene.stage.frame(300);

  expect(scene.average.data().map(({ time }) => time)).toEqual(drawn().map(({ time }) => time));
  expect(newest().time).toBe(at(200));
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
  expect(drawn().at(-2)).toMatchObject({ high: ended.high * TICK, close: ended.close * TICK });
  expect(newest()).toEqual(running);
  const ends = scene.average.data().slice(-2) as readonly { value: number }[];
  expect(ends.map(({ value }) => value / TICK)).toEqual([values.at(199), values.at(200)]);
});

test("a correction in the past changes only that bar while the newest one runs on", () => {
  const last = scene.last();
  const old = scene.store.bars.at(-30) ?? last;
  scene.store.put([{ ...last, high: last.high + 40, close: last.high + 40 }]);
  scene.stage.frame();
  const view = picture();
  const rest = drawn().filter((_, index) => index !== 70 && index !== 99);

  scene.store.put([{ ...old, high: old.high + 3 }]);
  scene.stage.frame();

  expect(drawn()[70]?.high).toBe((old.high + 3) * TICK);
  expect(drawn().filter((_, index) => index !== 70 && index !== 99)).toEqual(rest);
  expect(picture()).toEqual(view);
  scene.settle();
  expect(newest()).toEqual({ ...last, high: last.high + 40, close: last.high + 40 });
});

test.each([
  { trader: "follows the market", back: -8 },
  { trader: "looks back", back: 20 },
])("old bars come in and leave without a jump while the trader $trader", ({ back }) => {
  lookBack(back);
  scene.stage.frame();
  const view = picture();

  scene.bars.grow();
  scene.stage.frame();
  expect(drawn()).toHaveLength(200);
  expect(picture()).toEqual(view);

  scene.bars.shrink();
  scene.stage.frame();
  expect(drawn()).toHaveLength(100);
  expect(picture()).toEqual(view);
});

test("new bars move the picture only when the newest one is in it", () => {
  const next = (index: number): void => scene.store.put([bar(at(index), 28_000, 28_000, 28_000, 28_000)]);
  const position = scene.chart.timeScale().scrollPosition();

  next(200);
  scene.stage.frame();
  expect(scene.chart.timeScale().scrollPosition()).toBe(position);

  lookBack(30);
  scene.stage.frame();
  const view = picture();
  next(201);
  next(202);
  scene.stage.frame();
  expect(picture()).toEqual(view);
});

test("a bar that was missing in the past is put in without moving what the trader looks at", () => {
  scene.store.put([bar(at(205), 28_000, 28_000, 28_000, 28_000)]);
  scene.stage.frame();
  lookBack(40);
  scene.stage.frame();
  const view = picture();

  scene.store.put([bar(at(202), 28_000, 28_000, 28_000, 28_000)]);
  scene.stage.frame();

  expect(drawn()).toHaveLength(102);
  expect(picture()).toEqual(view);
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

  expect(drawn()).toHaveLength(130);
  expect(drawn()[99]?.close).toBe(last.low * TICK);
  expect(newest().close).toBe(28_040);
});

const flat = (index: number): Bar => bar(at(index), 28_000, 28_000, 28_000, 28_000);

test("another contract that comes while the page is hidden is shown from its end", () => {
  lookBack(40);
  scene.settle();

  scene.stage.hide(true);
  scene.store.reset(closes(OPEN, prices(200, 3)), false);
  scene.store.put([flat(200)]);
  scene.store.reset([...closes(OPEN, prices(200, 3)), flat(200), flat(201)], true);
  scene.stage.hide(false);
  scene.settle();

  expect(newest()).toEqual(flat(201));
  expect(scene.room()).toBeCloseTo(ROOM, 5);
});

test("a reconnect while the page is hidden leaves the picture where it was", () => {
  const all = closes(OPEN, prices(200));
  scene.store.reset(all.filter((_, index) => index < 105 || index > 109), false);
  lookBack(40);
  scene.settle();
  const view = picture();

  scene.stage.hide(true);
  scene.store.reset(all, true);
  scene.store.put([flat(200)]);
  scene.stage.hide(false);
  scene.settle();

  expect(newest()).toEqual(flat(200));
  expect(picture()).toEqual(view);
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
  expect(newest()).toEqual(scene.store.bars.at(-1));
});

test("near the left end older bars come by themselves, one portion after the other until there are enough", () => {
  scene.dispose();
  scene = openScene({ length: 900 });
  lookBack(40);
  scene.stage.frame();
  const view = picture();

  scene.settle();

  expect(drawn()).toHaveLength(300);
  expect(picture()).toEqual(view);
});

test("the old bars leave when the trader is back at the market and the chart has become long", () => {
  scene.dispose();
  scene = openScene({ length: 900, size: 300 });
  lookBack(250);
  scene.settle();
  expect(drawn()).toHaveLength(600);

  scene.showLatest();
  scene.store.put([bar(at(900), 28_000, 28_000, 28_000, 28_000)]);
  scene.settle();

  expect(drawn()).toHaveLength(300);
  expect(newest().time).toBe(at(900));
  expect(scene.room()).toBeCloseTo(ROOM, 5);
});

test("another series is shown from its end with automatic scale", () => {
  lookBack(50);
  scene.candles.priceScale().setAutoScale(false);

  scene.store.reset(closes(OPEN, prices(300, 5)), false);
  scene.stage.frame();

  expect(newest()).toEqual(scene.store.bars.at(-1));
  expect(scene.room()).toBeCloseTo(ROOM, 5);
  expect(scene.candles.priceScale().options().autoScale).toBe(true);
});

test("after a reconnect the bars are new and the picture is the old one", () => {
  lookBack(30);
  scene.candles.priceScale().setAutoScale(false);
  scene.stage.frame();
  const view = picture();

  scene.store.reset(closes(OPEN, prices(212)), true);
  scene.stage.frame();

  expect(drawn()).toHaveLength(112);
  expect(picture()).toEqual(view);
  expect(scene.candles.priceScale().options().autoScale).toBe(false);
});

test("a reconnect does not glide to the price that was missed", () => {
  scene.store.reset(closes(OPEN, [...prices(199), 28_400]), true);

  expect(newest().close).toBe(28_400);
});

test("a chart without bars waits for the first ones", () => {
  scene.store.reset([], false);
  scene.stage.frame();
  expect(drawn()).toHaveLength(0);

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

  expect(newest().close).toBe(last.high + 40);
});

test("the longer charts take a price at once and then at most four times a second", () => {
  scene.dispose();
  scene = openScene({ isMain: false });
  const last = scene.last();
  const update = vi.spyOn(scene.candles, "update");

  for (let index = 0; index < 60; index += 1) {
    scene.store.put([{ ...last, high: last.high + index, close: last.high + index }]);
    if (index === 0) expect(newest().close).toBe(last.high);
    scene.stage.frame(1000 / 60);
  }

  expect(update.mock.calls.length).toBeLessThanOrEqual(5);
  scene.settle();
  expect(newest().close).toBe(last.high + 59);
});

test("everybody who asked for it works in every paint, and a failure stops nobody", () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  let paints = 0;
  scene.onPaint(() => {
    throw new Error("broken");
  });
  const stop = scene.onPaint(() => (paints += 1));
  const next = (index: number): void => {
    scene.store.put([bar(at(index), 28_000, 28_000, 28_000, 28_000)]);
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
