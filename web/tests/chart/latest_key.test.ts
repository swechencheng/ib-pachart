// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test } from "vitest";
import { showLatestKey } from "../../src/chart/latest_key.ts";
import { at, openScene, type Scene } from "./scene.ts";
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
  lookAt(40);
  scene.store.put([{ ...scene.last(), time: at(200) }]);
  scene.settle();
  expect(key()?.hidden).toBe(false);

  key()?.click();
  scene.settle();

  expect(key()?.hidden).toBe(true);
  expect(scene.chart.timeScale().scrollPosition()).toBeCloseTo(8, 5);
});

test("after the end the key is gone and scrolling goes on without it", () => {
  stop();

  lookAt(20);

  expect(key()).toBeNull();
});
