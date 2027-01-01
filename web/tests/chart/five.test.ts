// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createFiveMinuteChart, type FiveMinuteChart } from "../../src/chart/five.ts";
import { measuresOf } from "../../src/chart/look.ts";
import { live } from "../../src/data/live.ts";
import { connectServer } from "../../src/net/api.ts";
import { hours, isBarCountShown, shownLevels } from "../../src/settings.ts";
import { market } from "../../src/state.ts";
import { theme } from "../../src/theme.ts";
import { barsUntil, openChartPage, openMarket, type Page, REGULAR, SESSIONS, watch } from "./page.ts";
import { at } from "./scene.ts";
import { closeStage, type Stroke } from "./stage.ts";

let page: Page;
let chart: FiveMinuteChart;
function open(isPhone = false): readonly Stroke[] {
  chart = createFiveMinuteChart(page.root, { isPhone });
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
const countOf = (strokes: readonly Stroke[], colour: string): number =>
  strokes.filter(({ name, line }) => name === "stroke" && line === colour).length;
const words = (): string => page.root.querySelector(".readout")?.textContent ?? "";
/** One frame, and the moment after it in which the texts of the page follow. */
async function frame(ms?: number): Promise<readonly Stroke[]> {
  const strokes = page.frame(ms);
  await Promise.resolve();
  return strokes;
}

test("the chart puts a canvas, the readout and the key for the newest bar into its element", () => {
  open();

  expect(Array.from(page.root.children, ({ className }) => className)).toEqual(["chart-canvas", "readout", "latest"]);
  expect(chart.root).toBe(page.root);
  expect(words()).toMatch(/^MESH7 5mBar10O7/);
});

test("candles, three averages, the levels and the last price are drawn", () => {
  const strokes = open();

  const { up, down, ema5m, ema15m, ema1h, yesterday, today } = theme;
  expect(strokes.some(({ fill }) => fill === up || fill === down)).toBe(true);
  for (const colour of [ema5m, ema15m, ema1h, yesterday, today]) expect(countOf(strokes, colour)).toBeGreaterThan(0);
  const last = live.store.bars.at(-1)?.close ?? 0;
  expect(textsIn(strokes)).toContain((last / 4).toFixed(2));
});

test("while the market is open the time that is left stands at the axis", () => {
  const offset = at(3 * 288 + REGULAR + 9) * 1000 + 60_000 - Date.now();
  connectServer({ nowMs: () => Date.now() + offset } as unknown as Parameters<typeof connectServer>[0]);
  open();
  expect(textsIn(page.frame())).not.toContain("3:59");

  openMarket(true);

  expect(textsIn([...page.frame(1000), ...page.frame()])).toContain("3:59");
});

test("ticks and places can be turned into each other", () => {
  open();
  const { close = 0 } = live.store.bars.at(-1) ?? {};

  for (const ticks of [close, close - 3, close + 8]) expect(chart.ticksAt(chart.yOf(ticks) ?? 0)).toBe(ticks);
  expect(Number(chart.yOf(close + 4))).toBeLessThan(Number(chart.yOf(close)));
});

test("the layers above get the bars of the chart, the calendar and a scale that can be held", () => {
  open();

  expect(chart.bars.bars).toEqual(live.store.bars.slice(-chart.bars.bars.length));
  expect(chart.sessions()).toHaveLength(SESSIONS.length);
  const y = chart.yOf(28_000);
  const release = chart.holdScale();
  page.trade(29_000);
  page.settle();
  expect(chart.yOf(28_000)).toBe(y);
  release();
  page.settle();
  expect(chart.yOf(28_000)).not.toBe(y);
});

test("a layer that fails is reported once and stops nobody", () => {
  const report = vi.spyOn(console, "error").mockImplementation(() => {});
  open();
  let paints = 0;
  chart.onPaint(() => {
    throw new Error("broken");
  });
  const stop = chart.onPaint(() => void (paints += 1));

  page.trade(28_001);
  page.frame();
  page.trade(28_002);
  page.frame();
  expect(paints).toBe(2);
  expect(report).toHaveBeenCalledTimes(1);

  stop();
  page.trade(28_003);
  page.frame();
  expect(paints).toBe(2);
});

test("with the regular hours only, the bars, the averages and the levels are those of the day", async () => {
  open();
  const lighter = (strokes: readonly Stroke[]): number => strokes.filter(({ name, fill }) => name === "fillRect" && fill === `${theme.key}73`).length;
  page.trade(28_001);
  expect(lighter(await frame())).toBeGreaterThan(0);

  hours.value = "regular";
  const strokes = page.settle();

  expect(chart.bars.bars.every(({ time }) => ((time - at(0)) / 300) % 288 >= REGULAR)).toBe(true);
  expect(lighter(strokes)).toBe(0);
  const { barSpacing } = chart.chart.timeScale().options();
  expect(chart.chart.timeScale().scrollPosition() * barSpacing).toBeCloseTo(measuresOf({ isMain: true, isPhone: false }).room, 5);
});

test("a level that is switched off disappears", () => {
  open();
  const levelsIn = (strokes: readonly Stroke[]): number => countOf(strokes, theme.today) + countOf(strokes, theme.yesterday);
  page.trade(28_001);
  const before = levelsIn(page.frame());

  shownLevels.value = { ...shownLevels.value, yesterdayHigh: false };

  expect(levelsIn(page.frame())).toBe(before - 1);
});

test("the bars of the day are counted until that is switched off, and the switch says so", async () => {
  open();
  const counted = (strokes: readonly Stroke[]): string[] => textsIn(strokes).filter((text) => /^\d+$/.test(text));
  page.trade(28_001);
  expect(counted(page.frame())).toEqual(["2", "4", "6", "8", "10"]);
  const key = page.root.querySelector<HTMLButtonElement>(".readout button");
  expect(key?.textContent).toBe("Bar count");

  key?.click();

  expect(isBarCountShown.value).toBe(false);
  expect(counted(page.frame())).toEqual([]);
  await frame();
  expect(key?.textContent).toBe("Bar count off");

  key?.click();

  await frame();
  expect(key?.textContent).toBe("Bar count");
});

test("another symbol brings its own name, tick size and decimals", async () => {
  open();
  const bars = barsUntil(300).map((bar) => ({ ...bar, open: bar.open - 9000, high: bar.high - 9000, low: bar.low - 9000, close: bar.close - 9000 }));

  watch({ symbol: "MBT", tickSize: 5, decimals: 0 }, "MBTF7", bars);
  const strokes = page.settle();
  await frame();

  const last = String((bars.at(-1)?.close ?? 0) * 5);
  expect(textsIn(strokes)).toContain(last);
  expect(words()).toMatch(/^MBTF7 5m/);
  expect(words()).toContain(`C${last}`);
  expect(chart.ticksAt(chart.yOf(19_010) ?? 0)).toBe(19_010);
});

test("on the phone there is only the name beside the chart", () => {
  open(true);

  expect(page.root.querySelector(".readout > strong")?.textContent).toBe("MESH7 5m");
  expect(page.root.querySelector("dl")?.hidden).toBe(true);
  expect(page.root.querySelector(".averages")).toBeNull();
});

test("before the first word of the server the chart is empty and does not fail", () => {
  market.value = null;
  live.store.reset([], false);

  open();

  expect(words()).toMatch(/^5m/);
  expect(chart.yOf(28_000)).toBeNull();
  expect(chart.ticksAt(100)).toBeNull();
});

test("a chart that is taken away leaves nothing behind", () => {
  openMarket(true);
  const listeners = vi.spyOn(document, "addEventListener");
  const removed = vi.spyOn(document, "removeEventListener");
  const timers = vi.getTimerCount();
  open();

  chart.dispose();
  page.settle();

  expect(page.root.children).toHaveLength(0);
  expect(vi.getTimerCount()).toBe(timers);
  expect(removed.mock.calls.length).toBeGreaterThanOrEqual(listeners.mock.calls.length);
  page.trade(28_004);
  shownLevels.value = { ...shownLevels.value, todayLow: false };
  expect(page.waiting()).toBe(0);
});
