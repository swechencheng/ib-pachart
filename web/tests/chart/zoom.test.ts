// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test } from "vitest";
import { openScene, type Scene } from "./scene.ts";
import { closeStage } from "./stage.ts";

let scene: Scene;
beforeEach(() => {
  scene = openScene({ isStill: true });
});
afterEach(() => {
  scene.dispose();
  closeStage();
});

const spacing = (): number => scene.chart.timeScale().options().barSpacing;

function wheel(deltaY: number, deltaX = 0): void {
  const place = { clientX: 300, clientY: 100, bubbles: true, cancelable: true };
  scene.chart.chartElement().dispatchEvent(new WheelEvent("wheel", { deltaY, deltaX, ...place }));
}

test("the wheel changes the size of the candles and leaves the newest one where it is", () => {
  const [size, room] = [spacing(), scene.room()];

  wheel(-100);
  scene.stage.frame();
  expect(spacing()).toBeCloseTo(size * 1.1, 5);
  expect(scene.room()).toBeCloseTo(room, 5);

  wheel(-100);
  wheel(-100);
  wheel(300);
  scene.stage.frame();
  expect(spacing()).toBeCloseTo(size * 1.1 ** 3 * 0.9, 5);
  expect(scene.room()).toBeCloseTo(room, 5);
});

test("a slanting swipe on a touchpad scrolls as far as a level one", () => {
  const room = scene.room();
  wheel(0, 50);
  scene.stage.frame();
  const scrolled = scene.room() - room;
  expect(Math.abs(scrolled)).toBeGreaterThan(10);

  wheel(-20, 50);
  scene.stage.frame();

  expect(scene.room()).toBeCloseTo(room + 2 * scrolled, 5);
});

test("among old bars the one at the right edge stays", () => {
  scene.chart.timeScale().scrollToPosition(-30, false);
  scene.settle();

  wheel(-100);
  scene.stage.frame();

  expect(scene.chart.timeScale().scrollPosition()).toBeCloseTo(-30, 5);
});

test("back from the past the newest candle has its room again, however large the candles are", () => {
  const room = scene.room();
  scene.chart.timeScale().scrollToPosition(-30, false);
  scene.settle();
  wheel(-100);
  wheel(-100);

  scene.showLatest();
  scene.stage.frame();

  expect(scene.room()).toBeCloseTo(room, 5);
});

test("in a window of another size neither the candles nor the room beside the newest one change", () => {
  const [size, room] = [spacing(), scene.room()];

  scene.stage.resize(1100, 500);
  scene.settle();

  expect(scene.chart.paneSize().width).toBeGreaterThan(1000);
  expect([spacing(), scene.room()]).toEqual([size, room]);
});
