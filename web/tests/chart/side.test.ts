// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createSideChart } from "../../src/chart/side.ts";
import { live } from "../../src/data/live.ts";
import { hours } from "../../src/settings.ts";
import { theme } from "../../src/theme.ts";
import { openChartPage, openMarket, type Page } from "./page.ts";
import { closeStage, type Stroke } from "./stage.ts";

let page: Page;
let chart: { dispose(): void };
function open(frame: "15m" | "1h"): readonly Stroke[] {
  chart = createSideChart(page.root, frame);
  return page.settle();
}
beforeEach(() => {
  page = openChartPage();
});
afterEach(() => {
  if (page.root.children.length > 0) chart.dispose();
  closeStage();
});

const textsIn = (strokes: readonly Stroke[]): string[] => strokes.filter(({ name }) => name === "fillText").map(({ args }) => String(args[0]).trim());
const linesOf = (strokes: readonly Stroke[], colour: string): readonly Stroke[] =>
  strokes.filter(({ name, line }) => name === "stroke" && line === colour);

test("a side chart has its name, the way back to the newest bar, and nothing else beside the canvas", () => {
  open("15m");

  expect(Array.from(page.root.children, ({ className }) => className)).toEqual(["chart-canvas", "readout", "latest"]);
  expect(page.root.querySelector(".readout")?.textContent).toBe("15m");
  expect(page.root.querySelector("a")).toBeNull();
});

test("who has scrolled back finds the newest bar with one press", () => {
  open("1h");
  const key = page.root.querySelector<HTMLButtonElement>(".latest");
  expect(key?.hidden).toBe(true);

  page.root.querySelector(".tv-lightweight-charts")?.dispatchEvent(new WheelEvent("wheel", { deltaX: -3000, cancelable: true }));
  page.settle();
  expect(key?.hidden).toBe(false);

  key?.click();
  page.settle();
  expect(key?.hidden).toBe(true);
});

test("its average has the look that it has on the five-minute chart", () => {
  const quarter = linesOf(open("15m"), theme.ema15m);
  expect(quarter.length).toBeGreaterThan(0);
  expect(quarter[0]?.dash).toEqual([]);
  chart.dispose();

  const hour = linesOf(open("1h"), theme.ema1h);
  expect(hour.length).toBeGreaterThan(0);
  expect(hour[0]?.dash).not.toEqual([]);
});

test("it shows the last price without the time that is left, and neither levels nor light", () => {
  openMarket(true);

  const strokes = open("1h");

  const last = live.store.bars.at(-1)?.close ?? 0;
  expect(textsIn(strokes)).toContain((last / 4).toFixed(2));
  expect(textsIn(strokes).some((text) => /^\d:\d\d$/.test(text))).toBe(false);
  expect(linesOf(strokes, theme.today)).toHaveLength(0);
  expect(strokes.some(({ name, fill }) => name === "fillRect" && fill === `${theme.key}73`)).toBe(false);
});

test("the last price is exact a moment after the trade, but the chart paints only a few times per second", () => {
  open("15m");
  let paints = 0;

  for (let index = 1; index <= 60; index += 1) {
    page.trade(28_000 + (index % 9));
    paints += page.frame().length > 0 ? 1 : 0;
  }
  page.trade(28_021);

  expect(paints).toBeLessThan(6);
  expect(textsIn(page.frame(300))).toContain("7005.25");
});

test("it follows the choice of the hours", () => {
  open("1h");
  const before = live.bars["1h"].bars.length;

  hours.value = "regular";

  expect(live.bars["1h"].bars.length).toBeLessThan(before);
  expect(page.settle().length).toBeGreaterThan(0);
});

test("a chart that is taken away leaves nothing behind", () => {
  const timers = vi.getTimerCount();
  open("15m");
  page.trade(28_001);
  page.trade(28_002);

  chart.dispose();
  page.trade(28_003);

  expect(page.root.children).toHaveLength(0);
  expect(vi.getTimerCount()).toBe(timers);
  expect(page.waiting()).toBe(0);
});
