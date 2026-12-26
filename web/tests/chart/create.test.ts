// @vitest-environment happy-dom
import { CandlestickSeries, type UTCTimestamp } from "lightweight-charts";
import { afterEach, beforeEach, expect, test } from "vitest";
import { createLocalChart } from "../../src/chart/create.ts";
import { closeStage, openStage, type Stage, type Stroke } from "./stage.ts";

let stage: Stage;
beforeEach(() => {
  stage = openStage();
});
afterEach(closeStage);

const texts = (strokes: readonly Stroke[]): unknown[] => strokes.filter(({ name }) => name === "fillText").map(({ args }) => args[0]);
const role = { isMain: true, isPhone: false };

/** Bars from noon to midnight UTC, five minutes each. */
function draw(isMain = true): { chart: ReturnType<typeof createLocalChart>; drawn: readonly Stroke[] } {
  const chart = createLocalChart(stage.root, { ...role, isMain });
  const start = Date.UTC(2027, 0, 14, 12) / 1000;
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

test("the hours on the axis are those of the viewer", () => {
  const { drawn } = draw();
  const local = (hour: number): string =>
    new Date(Date.UTC(2027, 0, 14, hour)).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

  expect(texts(drawn)).toContain(local(18));
  expect(texts(drawn)).toContain(local(20));
});

test("a day begins at the viewer's midnight", () => {
  const { drawn } = draw();
  const midnight = new Date(2027, 0, 15).getTime();
  const isShown = midnight < Date.UTC(2027, 0, 15);

  expect(texts(drawn).includes("Fri 15")).toBe(isShown);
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
