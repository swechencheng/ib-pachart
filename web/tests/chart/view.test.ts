// @vitest-environment happy-dom
/** What happens to the picture of a trader who does not touch the chart while its bars change. */

import { afterEach, beforeEach, expect, test } from "vitest";
import { closes, OPEN } from "../data/build.ts";
import { at, flat, openScene, prices, ROOM, type Scene } from "./scene.ts";
import { closeStage } from "./stage.ts";

let scene: Scene;
beforeEach(() => {
  scene = openScene();
});
afterEach(() => {
  scene.dispose();
  closeStage();
});

test("on a narrow chart the room beside the newest bar takes no more than a third", () => {
  scene.dispose();
  scene = openScene({ width: 480 });
  const third = scene.chart.paneSize().width / 3;
  expect(third).toBeLessThan(ROOM);
  expect(scene.room()).toBeCloseTo(third, 5);

  scene.lookBack(40);
  scene.settle();
  scene.showLatest();
  scene.settle();
  expect(scene.room()).toBeCloseTo(third, 5);

  scene.stage.resize(800, 500);
  scene.store.reset(closes(OPEN, prices(200, 3)), false);
  scene.settle();
  expect(scene.room()).toBeCloseTo(ROOM, 5);
});

test.each([8, 0.5, -0.5])("while a part of the newest bar is in the picture, the next one comes to its place (%f places before the edge)", (places) => {
  scene.lookBack(-places);
  scene.settle();

  scene.store.put([flat(200)]);
  scene.settle();

  expect(scene.chart.timeScale().scrollPosition()).toBeCloseTo(places, 5);
});

test.each([
  { bars: "new bars", indices: [200, 201] },
  { bars: "a bar that was missing before the picture", indices: [90] },
  { bars: "a bar that was missing after the picture", indices: [195] },
])("$bars do not move what the trader looks at in the past", ({ indices }) => {
  scene.store.reset(closes(OPEN, prices(200)).filter((_, index) => !indices.includes(index)), false);
  scene.lookBack(20.4);
  scene.settle();
  const view = scene.picture();

  scene.store.put(indices.map(flat));
  scene.settle();

  expect(scene.drawn().filter(({ time }) => indices.map(at).includes(time))).toEqual(indices.map(flat));
  expect(scene.picture()).toEqual(view);
});

/** The library scrolls only when it paints, and before that more bars can come. */
test.each([
  { chart: "the five-minute chart", isMain: true, bars: "a missing and a new bar", indices: [199, 90, 200] },
  { chart: "a longer chart", isMain: false, bars: "a missing and a new bar", indices: [90, 200] },
  { chart: "the five-minute chart", isMain: true, bars: "two missing bars", indices: [90, 92] },
])("$bars before $chart is painted do not move what the trader looks at", ({ isMain, indices }) => {
  scene.dispose();
  scene = openScene({ isMain });
  scene.store.reset(closes(OPEN, prices(200)).filter((_, index) => index !== 90 && index !== 92), false);
  scene.lookBack(20);
  scene.settle();
  const view = scene.picture();

  for (const index of indices) scene.store.put([flat(index)]);
  scene.settle();

  expect(scene.drawn().at(-1)).toEqual(scene.last());
  expect(scene.picture()).toEqual(view);
});

test("who goes back to the newest bar gets there although other bars come before the chart is painted", () => {
  scene.store.reset(closes(OPEN, prices(200)).filter((_, index) => index !== 90), false);
  scene.lookBack(40);
  scene.settle();

  scene.showLatest();
  scene.store.put([flat(90)]);
  scene.store.put([flat(200)]);
  scene.settle();

  expect(scene.room()).toBeCloseTo(ROOM, 5);
});

test.each([
  { trader: "follows the market", back: -8 },
  { trader: "looks back", back: 20.4 },
])("old bars come in and leave without a jump while the trader $trader", ({ back }) => {
  scene.lookBack(back);
  scene.stage.frame();
  const view = scene.picture();

  scene.bars.grow();
  scene.stage.frame();
  expect(scene.drawn()).toHaveLength(200);
  expect(scene.picture()).toEqual(view);

  scene.bars.shrink();
  scene.stage.frame();
  expect(scene.drawn()).toHaveLength(100);
  expect(scene.picture()).toEqual(view);
});

test("near the left end older bars come by themselves, one portion after the other until there are enough", () => {
  scene.dispose();
  scene = openScene({ length: 900 });
  scene.lookBack(40);
  scene.stage.frame();
  const view = scene.picture();

  scene.settle();

  expect(scene.drawn()).toHaveLength(300);
  expect(scene.picture()).toEqual(view);
});

test("the old bars leave when the trader is back at the market and the chart has become long", () => {
  scene.dispose();
  scene = openScene({ length: 900, size: 300 });
  scene.lookBack(250);
  scene.settle();
  expect(scene.drawn()).toHaveLength(600);

  scene.showLatest();
  scene.store.put([flat(900)]);
  scene.settle();

  expect(scene.drawn()).toHaveLength(300);
  expect(scene.drawn().at(-1)?.time).toBe(at(900));
  expect(scene.room()).toBeCloseTo(ROOM, 5);
});

test("another series is shown from its end with automatic scale", () => {
  scene.lookBack(50);
  scene.candles.priceScale().setAutoScale(false);

  scene.store.reset(closes(OPEN, prices(300, 5)), false);
  scene.stage.frame();

  expect(scene.drawn().at(-1)).toEqual(scene.last());
  expect(scene.room()).toBeCloseTo(ROOM, 5);
  expect(scene.candles.priceScale().options().autoScale).toBe(true);
});

test("after a reconnect the bars are new and the picture is the old one", () => {
  scene.lookBack(30);
  scene.candles.priceScale().setAutoScale(false);
  scene.stage.frame();
  const view = scene.picture();

  scene.store.reset(closes(OPEN, prices(212)), true);
  scene.stage.frame();

  expect(scene.drawn()).toHaveLength(112);
  expect(scene.picture()).toEqual(view);
  expect(scene.candles.priceScale().options().autoScale).toBe(false);
});

test("another contract that comes while the page is hidden is shown from its end", () => {
  scene.lookBack(40);
  scene.settle();
  const bars = closes(OPEN, prices(200, 3));

  scene.stage.hide(true);
  scene.store.reset(bars, false);
  scene.store.put([flat(200)]);
  scene.store.reset([...bars, flat(200), flat(201)], true);
  scene.stage.hide(false);
  scene.settle();

  expect(scene.drawn().at(-1)).toEqual(flat(201));
  expect(scene.room()).toBeCloseTo(ROOM, 5);
});

test("a reconnect while the page is hidden leaves the picture where it was", () => {
  const all = closes(OPEN, prices(200));
  scene.store.reset(all.filter((_, index) => index < 105 || index > 109), false);
  scene.lookBack(40);
  scene.settle();
  const view = scene.picture();

  scene.stage.hide(true);
  scene.store.reset(all, true);
  scene.store.put([flat(200)]);
  scene.stage.hide(false);
  scene.settle();

  expect(scene.drawn().at(-1)).toEqual(flat(200));
  expect(scene.picture()).toEqual(view);
});
