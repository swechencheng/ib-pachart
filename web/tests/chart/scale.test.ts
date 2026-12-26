// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test } from "vitest";
import { createTickScale, type TickScale } from "../../src/chart/scale.ts";
import { closes, OPEN } from "../data/build.ts";
import { openScene, type Scene } from "./scene.ts";
import { closeStage } from "./stage.ts";

let scene: Scene;
let scale: TickScale;
beforeEach(() => {
  scene = openScene();
  scale = createTickScale(scene.candles, () => 0.25);
});
afterEach(closeStage);

const isAutomatic = (): boolean => scene.candles.priceScale().options().autoScale;

test("a price has a place and every place has the nearest tick", () => {
  const [high, low] = [scale.yOf(28_010), scale.yOf(28_009)];
  if (high === null || low === null) throw new Error("no place");

  expect(high).toBeLessThan(low);
  expect(scale.ticksAt(high)).toBe(28_010);
  expect(scale.ticksAt(low + (high - low) * 0.4)).toBe(28_009);
  expect(scale.ticksAt(low + (high - low) * 0.6)).toBe(28_010);
});

test("an empty chart has no places", () => {
  scene.store.reset([], false);
  scene.settle();

  expect(scale.yOf(28_000)).toBeNull();
  expect(scale.ticksAt(100)).toBeNull();
});

test("the scale stands still until the last one who holds it lets go", () => {
  const first = scale.hold();
  const second = scale.hold();
  const place = scale.yOf(28_000);

  scene.store.put([{ ...scene.last(), high: 28_400, close: 28_400 }]);
  scene.settle();
  expect(scale.yOf(28_000)).toBe(place);
  first();
  first();
  expect(isAutomatic()).toBe(false);
  second();
  scene.settle();

  expect(isAutomatic()).toBe(true);
  expect(scale.yOf(28_000)).not.toBe(place);
});

test("a scale the trader has set himself stays his after a hold", () => {
  scene.candles.priceScale().setAutoScale(false);

  scale.hold()();

  expect(isAutomatic()).toBe(false);
});

test("another symbol in the middle of a hold gets its own scale", () => {
  const release = scale.hold();

  scene.store.reset(closes(OPEN, [80_000, 80_010]), false);
  scene.settle();
  expect(scale.yOf(80_005)).toBeGreaterThan(0);
  release();

  expect(isAutomatic()).toBe(true);
});
