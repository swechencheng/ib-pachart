// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test } from "vitest";
import { showLatestKey } from "../../src/chart/latest_key.ts";
import { at, openScene, type Scene, TICK } from "./scene.ts";
import { closeStage } from "./stage.ts";

let scene: Scene;
let stop: () => void;
beforeEach(() => {
  scene = openScene({ isStill: true });
  stop = showLatestKey(scene.stage.root, scene);
  scene.settle();
});
afterEach(closeStage);

const key = (): HTMLButtonElement | null => scene.stage.root.querySelector("button");
function lookAt(barsBack: number): void {
  scene.chart.timeScale().scrollToPosition(-barsBack, false);
  scene.settle();
}

test("the key is there only while the newest bar is not in the picture", () => {
  expect(key()?.hidden).toBe(true);

  lookAt(20);
  expect(key()?.hidden).toBe(false);
  expect(key()?.textContent).toBe("Latest");

  lookAt(-3);
  expect(key()?.hidden).toBe(true);
});

test("a press brings back the newest bar, also after new ones have come", () => {
  const room = scene.room();
  lookAt(40);
  scene.store.put([{ ...scene.last(), time: at(200) }]);
  scene.settle();
  expect(key()?.hidden).toBe(false);

  key()?.click();
  scene.settle();

  expect(key()?.hidden).toBe(true);
  expect(scene.room()).toBeCloseTo(room, 5);
});

/** Prices are around 7000. */
function scaleByHand(from: number, to: number): void {
  scene.candles.priceScale().setVisibleRange({ from, to });
  scene.settle();
}

test("a price that has left a scale set by hand gets the key too, and a press shows it again", () => {
  scaleByHand(6900, 6950);
  expect(key()?.hidden).toBe(false);

  key()?.click();
  scene.settle();

  const y = scene.candles.priceToCoordinate(scene.last().close * TICK) ?? -1;
  expect(y).toBeGreaterThan(0);
  expect(y).toBeLessThan(scene.chart.paneSize().height);
  expect(key()?.hidden).toBe(true);
});

test("a press leaves a scale set by hand as it is, if the newest price is in it", () => {
  scaleByHand(6900, 7100);
  lookAt(40);

  key()?.click();
  scene.settle();

  expect(scene.candles.priceScale().getVisibleRange()).toEqual({ from: 6900, to: 7100 });
});

test("after the end the key is gone and scrolling goes on without it", () => {
  stop();

  lookAt(20);

  expect(key()).toBeNull();
});
