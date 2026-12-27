// @vitest-environment happy-dom
import { CandlestickSeries, type UTCTimestamp } from "lightweight-charts";
import { afterEach, beforeEach, expect, test } from "vitest";
import { createLocalChart } from "../../src/chart/create.ts";
import type { ChartRole } from "../../src/chart/look.ts";
import { closeStage, openStage, type Stage, type Stroke } from "./stage.ts";

let stage: Stage;
beforeEach(() => {
  stage = openStage();
});
afterEach(closeStage);

const texts = (strokes: readonly Stroke[]): unknown[] => strokes.filter(({ name }) => name === "fillText").map(({ args }) => args[0]);
const role = { isMain: true, isPhone: false };

/** Twelve hours of five-minute bars, until two o'clock in the viewer's night. */
function draw(isMain = true): { chart: ReturnType<typeof createLocalChart>; drawn: readonly Stroke[] } {
  const chart = createLocalChart(stage.root, { ...role, isMain });
  const start = new Date(2027, 0, 14, 14).getTime() / 1000;
  const rows = Array.from({ length: 144 }, (_, index) => ({
    time: (start + index * 300) as UTCTimestamp,
    open: 10,
    high: 12,
    low: 9,
    close: 11,
  }));
  chart.chart.addSeries(CandlestickSeries).setData(rows);
  return { chart, drawn: stage.frame() };
}

test("hours and days on the axis are those of the viewer", () => {
  const { drawn } = draw();

  expect(texts(drawn)).toEqual(expect.arrayContaining(["22:00", "23:00", "Fri 15", "01:00"]));
});

test("beside the newest candle there is room for the chips of the orders, but only where they are", () => {
  const roomAndCandle = (own: ChartRole): readonly [number, number] => {
    const { chart, dispose } = createLocalChart(stage.root, own);
    const { barSpacing, rightOffset } = chart.timeScale().options();
    dispose();
    return [barSpacing * rightOffset, barSpacing];
  };

  // The widest of the usual chips is the one of a waiting entry with its risk. It begins 187 px before the axis.
  const [room, candle] = roomAndCandle(role);
  expect(room - candle / 2).toBeGreaterThan(187);
  expect(roomAndCandle({ ...role, isPhone: true })[0]).toBeLessThan(30);
  expect(roomAndCandle({ ...role, isMain: false })[0]).toBeLessThan(30);
});

test("only the main chart carries the logo, and its link does not name this page", () => {
  const { chart } = draw(false);
  expect(stage.root.querySelector("a")).toBeNull();
  chart.dispose();

  draw();
  const link = stage.root.querySelector("a");
  expect(link?.href).toBe("https://www.tradingview.com/");
  expect(link?.rel).toBe("noopener noreferrer");
});

test("a touch that the system takes away ends for the chart too", () => {
  const { chart } = draw();
  const canvas = stage.root.querySelector("canvas");
  const heard: Event[] = [];
  stage.root.addEventListener("touchend", (event) => heard.push(event));

  canvas?.dispatchEvent(new TouchEvent("touchcancel", { bubbles: true }));
  expect(heard).toHaveLength(1);

  chart.dispose();
  canvas?.dispatchEvent(new TouchEvent("touchcancel", { bubbles: true }));
  expect(heard).toHaveLength(1);
});

test("a disposed chart leaves nothing behind", () => {
  const { chart } = draw();

  chart.dispose();

  expect(stage.root.childElementCount).toBe(0);
  expect(stage.waiting()).toBe(0);
});
