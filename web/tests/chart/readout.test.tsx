// @vitest-environment happy-dom
import { signal } from "@preact/signals";
import { afterEach, beforeEach, expect, test } from "vitest";
import { showReadout } from "../../src/chart/readout.tsx";
import { priceText } from "../../src/format.ts";
import { closes, OPEN } from "../data/build.ts";
import { at, openScene, prices, type Scene, TICK } from "./scene.ts";
import { closeStage } from "./stage.ts";

const name = signal("MESH7 5m");
const isCounted = signal(true);
let grid = { tickSize: TICK, decimals: 2 };
let scene: Scene;
beforeEach(() => {
  name.value = "MESH7 5m";
  isCounted.value = true;
  grid = { tickSize: TICK, decimals: 2 };
  scene = openScene({ isStill: true });
});
afterEach(closeStage);

/** The bars from 190 on are in the regular hours. */
function show(isPhone = false): () => void {
  const numberOf = (time: number): number | null => (time < at(190) ? null : (time - at(190)) / 300 + 1);
  const stop = showReadout(scene.stage.root, scene, { name, textOf: (ticks) => priceText(ticks, grid), numberOf, isCounted, isPhone });
  scene.settle();
  return stop;
}
const readout = (): Element | null => scene.stage.root.querySelector(".readout");
/** The visible words, as they are read. */
function words(): string {
  const parts = Array.from(readout()?.querySelectorAll("strong, dl:not([hidden]) > div, .averages > span") ?? []);
  return parts.map(({ children, textContent }) => (children.length > 0 ? Array.from(children, (part) => part.textContent).join(" ") : textContent)).join(" | ");
}
/** One frame of the page: what changes in it reaches the texts right after it. */
async function frame(): Promise<void> {
  scene.stage.frame();
  await Promise.resolve();
}
const xOf = (index: number): number => Number(scene.chart.timeScale().timeToCoordinate(at(index) as never));

test("the newest bar with its number and prices, and the names of the averages", () => {
  scene.store.put([{ time: at(199), open: 28_000, high: 28_021, low: 27_998, close: 28_010 }]);
  show();

  expect(words()).toBe("MESH7 5m | Bar 10 | O 7000.00 | H 7005.25 | L 6999.50 | C 7002.50 | EMA 20 | 15m | 1h");
});

test("the bar under the pointer, and the newest one again when the pointer has left", async () => {
  show();
  const { open = 0 } = scene.store.bars[192] ?? {};
  const newest = words();

  scene.point(xOf(192), 100);
  await frame();
  expect(words()).toContain(`Bar 3 | O ${priceText(open, grid)}`);

  scene.leave();
  await frame();
  expect(words()).toBe(newest);
});

test("right of the newest bar the pointer shows the newest one", async () => {
  show();
  const newest = words();

  scene.point(xOf(199) + 40, 100);
  await frame();

  expect(words()).toBe(newest);
});

test("outside of the regular hours a bar has no number, and its prices stay where they were", async () => {
  show();

  scene.point(xOf(150), 100);
  await frame();

  expect(words()).not.toContain("Bar");
  expect(readout()?.querySelectorAll("dl > div")).toHaveLength(5);
});

test("on the phone there is only the name until a finger holds the crosshair", async () => {
  show(true);
  expect(words()).toBe("MESH7 5m");

  scene.point(xOf(195), 100);
  await frame();
  expect(words()).toMatch(/^MESH7 5m \| O 70\d\d\.\d\d \| H 70\d\d\.\d\d \| L \d{4}\.\d\d \| C 70\d\d\.\d\d$/);

  scene.leave();
  await frame();
  expect(words()).toBe("MESH7 5m");
});

test("the last word of the legend switches the numbers below the bars on and off", async () => {
  show();
  const key = readout()?.querySelector("button");
  const isPressed = () => key?.getAttribute("aria-pressed");
  expect(key?.textContent).toBe("Bar count");
  expect(isPressed()).toBe("true");

  key?.click();
  expect(isCounted.value).toBe(false);
  await expect.poll(isPressed).toBe("false");

  key?.click();
  expect(isCounted.value).toBe(true);
  await expect.poll(isPressed).toBe("true");
});

test("on the phone the chart has no switch", () => {
  show(true);

  expect(readout()?.querySelector("button")).toBeNull();
});

test("the text changes once per frame, however many prices come", async () => {
  show();
  const before = words();
  const changes: MutationRecord[] = [];
  const observer = new MutationObserver((records) => changes.push(...records));
  observer.observe(scene.stage.root, { characterData: true, childList: true, subtree: true });

  for (const close of [28_011, 28_012, 28_013]) {
    scene.store.put([{ ...scene.last(), close }]);
    await Promise.resolve();
  }
  expect(words()).toBe(before);
  await frame();

  expect(words()).toContain("C 7003.25");
  changes.push(...observer.takeRecords());
  expect(changes.length).toBeLessThanOrEqual(1);
});

test("another contract has another name and other decimals", async () => {
  show();

  name.value = "MBTF7 5m";
  grid = { tickSize: 5, decimals: 0 };
  scene.store.reset([{ time: at(150), open: 19_000, high: 19_010, low: 18_990, close: 19_001 }], false);
  await frame();

  expect(words()).toMatch(/^MBTF7 5m \| .*O 95000 \| H 95050 \| L 94950 \| C 95005 \|/);
});

test("another contract that comes under a resting mouse is read where the mouse is", async () => {
  show();
  scene.chart.timeScale().scrollToPosition(-30, false);
  scene.settle();
  const place = xOf(140);
  scene.point(place, 100);
  await frame();
  expect(words()).toContain(`O ${priceText(scene.store.bars[140]?.open ?? 0, grid)}`);

  scene.store.reset(closes(OPEN, prices(200, 3)), false);
  scene.settle();
  await frame();

  const under = scene.store.bars.find(({ time }) => time === scene.chart.timeScale().coordinateToTime(place));
  expect(under?.time).toBeGreaterThan(at(160));
  expect(words()).toContain(`O ${priceText(under?.open ?? 0, grid)} | H ${priceText(under?.high ?? 0, grid)}`);
});

test("an empty chart shows only its name", () => {
  scene.store.reset([], false);
  show();

  expect(words()).toBe("MESH7 5m | EMA 20 | 15m | 1h");
});

test("after the end nothing is left", async () => {
  const stop = show();
  stop();
  scene.settle();

  scene.point(xOf(195), 100);
  await frame();
  scene.store.put([{ ...scene.last(), close: 28_020 }]);
  scene.settle();

  expect(readout()).toBeNull();
  expect(scene.stage.waiting()).toBe(0);
});
