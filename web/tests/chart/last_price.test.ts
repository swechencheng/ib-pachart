// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test } from "vitest";
import type { ISeriesPrimitiveAxisView } from "lightweight-charts";
import { createLastPrice } from "../../src/chart/last_price.ts";
import { createTickScale } from "../../src/chart/scale.ts";
import type { Bar } from "../../src/data/types.ts";
import { theme } from "../../src/theme.ts";
import { openScene, type Scene } from "./scene.ts";
import { closeStage, type Stroke } from "./stage.ts";

let scene: Scene;
let left: number | null = null;
/** The newest bar of the market when it is not on the chart. */
let elsewhere: Bar | undefined;
beforeEach(() => {
  left = 247;
  elsewhere = undefined;
  scene = openScene();
  const { yOf } = createTickScale(scene.candles, () => 0.25);
  const textOf = (ticks: number): string => (ticks / 4).toFixed(2);
  const newest = (): Bar | undefined => elsewhere ?? scene.store.bars.at(-1);
  scene.candles.attachPrimitive(createLastPrice({ bars: scene.bars, newest, yOf, textOf, left: () => left }));
});
afterEach(closeStage);

/** A change of the running bar, and what the next frame draws. */
function draw(open: number, close: number): readonly Stroke[] {
  const last = scene.last();
  const [high, low] = [Math.max(last.high, open, close), Math.min(last.low, open, close)];
  scene.store.put([{ time: last.time, open, high, low, close }]);
  return scene.stage.frame();
}
/** The same, and every frame after it until the candle has arrived. */
function drawAll(open: number, close: number): (readonly Stroke[])[] {
  const frames = [draw(open, close)];
  while (scene.stage.waiting() > 0 && frames.length < 50) frames.push(scene.stage.frame());
  return frames;
}
const textIn = (strokes: readonly Stroke[], text: string): Stroke | undefined =>
  strokes.find(({ name, args }) => name === "fillText" && String(args[0]).trim() === text);
/** The middle of a label. The texts of the stage are 8 px high and stand on their line. */
const y = (stroke: Stroke | undefined): number => Number(stroke?.args[2]) - 4.5;
const exactly = (price: number): number => Math.round(scene.candles.priceToCoordinate(price) ?? Number.NaN);
const HEIGHT = 17;

/** Moves the prices by hand until this one is at that height. */
function moveScale(price: number, height: number): void {
  const { candles } = scene;
  const scale = candles.priceScale();
  const { from = 0, to = 0 } = scale.getVisibleRange() ?? {};
  const pricePerPixel = Number(candles.coordinateToPrice(0)) - Number(candles.coordinateToPrice(1));
  const shift = (height - Number(candles.priceToCoordinate(price))) * pricePerPixel;
  scale.setVisibleRange({ from: from + shift, to: to + shift });
}

/** An order near the last price, with a label of its own on the axis. */
function placeOrder(price: number): void {
  const label: ISeriesPrimitiveAxisView = {
    coordinate: () => scene.candles.priceToCoordinate(price) ?? 0,
    text: () => "order",
    textColor: () => theme.ink,
    backColor: () => theme.key,
  };
  const labels = [label];
  scene.candles.attachPrimitive({ priceAxisViews: () => labels });
}

test("the label shows the exact price at its place, in the colour of the bar", () => {
  const rising = draw(28_000, 28_011);

  expect(y(textIn(rising, "7002.75"))).toBe(exactly(7002.75));
  expect(rising.some(({ name, fill }) => name === "fill" && fill === theme.up)).toBe(true);

  const falling = draw(28_000, 27_999);
  expect(textIn(falling, "6999.75")).toBeDefined();
  expect(falling.some(({ name, fill }) => name === "fill" && fill === theme.down)).toBe(true);
});

test("both labels are at their place while the candle is still on its way, up or down", () => {
  for (const close of [28_010, 28_025, 28_002]) {
    const frames = drawAll(28_000, close);

    expect(frames.length).toBeGreaterThan(4);
    for (const strokes of frames) {
      expect(y(textIn(strokes, (close / 4).toFixed(2)))).toBe(exactly(close / 4));
      expect(y(textIn(strokes, "4:07"))).toBe(exactly(close / 4) + HEIGHT);
    }
  }
});

test("both labels are at their place while the trader looks at old bars, above the last visible close or below it", () => {
  scene.chart.timeScale().scrollToPosition(-60, false);
  scene.settle();
  const visible = scene.store.bars.at(-61)?.close ?? 0;

  for (const close of [visible + 6, visible - 6]) {
    const strokes = draw(28_000, close);
    expect(y(textIn(strokes, (close / 4).toFixed(2)))).toBe(exactly(close / 4));
    expect(y(textIn(strokes, "4:07"))).toBe(exactly(close / 4) + HEIGHT);
  }
});

test.each([
  { where: "above", price: 7005.25, from: 28_012, offset: -HEIGHT },
  { where: "below", price: 7004.75, from: 28_028, offset: 2 * HEIGHT },
])("the label of an order just $where the price makes room for both and does not jump", ({ price, from, offset }) => {
  placeOrder(price);
  drawAll(28_000, from);

  const places = drawAll(28_000, 28_020).map((strokes) => y(textIn(strokes, "order")));

  const [first = 0, last = 0] = [places[0], places.at(-1)];
  expect(places.length).toBeGreaterThan(4);
  expect(Math.abs(last - exactly(7005) - offset)).toBeLessThanOrEqual(1);
  expect(places.every((place, index) => (place - (places[index - 1] ?? place)) * Math.sign(last - first) >= 0)).toBe(true);
});

test("near the edge of the pane both labels stay inside, beyond it there are none", () => {
  const { height } = scene.chart.paneSize();
  drawAll(28_000, 28_010);

  moveScale(7002.5, height - 3);
  const near = scene.stage.frame();
  expect(Math.abs(y(textIn(near, "4:07")) - (height - HEIGHT / 2))).toBeLessThanOrEqual(1);
  expect(Math.abs(y(textIn(near, "7002.50")) - (height - 1.5 * HEIGHT))).toBeLessThanOrEqual(1);

  moveScale(7002.5, 3);
  expect(Math.abs(y(textIn(scene.stage.frame(), "7002.50")) - HEIGHT / 2)).toBeLessThanOrEqual(1);

  moveScale(7002.5, height + 3);
  expect(textIn(scene.stage.frame(), "4:07")).toBeUndefined();
});

test("the last half minute is amber and the last ten seconds are red", () => {
  const colourAt = (seconds: number, text: string): string | undefined => {
    left = seconds;
    return textIn(draw(28_000, 28_000 + (seconds % 9)), text)?.fill;
  };

  expect(colourAt(31, "0:31")).toBe(theme.ink);
  expect(colourAt(30, "0:30")).toBe(theme.warn);
  expect(colourAt(11, "0:11")).toBe(theme.warn);
  expect(colourAt(10, "0:10")).toBe(theme.alarm);
  expect(colourAt(1, "0:01")).toBe(theme.alarm);
});

test("while the market is closed only the price is there", () => {
  left = null;
  const strokes = draw(28_000, 28_010);
  const { canvas: axis } = textIn(strokes, "7002.50") ?? {};
  const onAxis = strokes.filter(({ name, canvas }) => name === "fillText" && canvas === axis);

  expect(onAxis.length).toBeGreaterThan(1);
  expect(onAxis.some(({ args }) => String(args[0]).includes(":"))).toBe(false);
});

test("a hairline runs through the whole pane at the price, one physical pixel high", () => {
  const strokes = draw(28_000, 28_010);
  const { width, height } = scene.chart.paneSize();
  const inPane = strokes.filter(({ canvas }) => canvas.width === width && canvas.height === height);
  const lines = inPane.filter(({ name, args }) => name === "fillRect" && args[0] === 0 && args[2] === width && args[3] === 1);

  expect(lines).toHaveLength(1);
  expect(Number(lines[0]?.args[1])).toBeCloseTo(scene.candles.priceToCoordinate(7002.5) ?? 0, 0);
});

test("a chart of the regular hours shows the price of the night, which has no bar on it", () => {
  elsewhere = { time: scene.last().time + 36_000, open: 28_018, high: 28_020, low: 28_013, close: 28_014 };

  const strokes = draw(28_000, 28_010);

  expect(y(textIn(strokes, "7003.50"))).toBe(exactly(7003.5));
  expect(y(textIn(strokes, "4:07"))).toBe(exactly(7003.5) + HEIGHT);
  expect(strokes.some(({ name, fill }) => name === "fill" && fill === theme.down)).toBe(true);
});

test("an empty chart has no label", () => {
  scene.store.reset([], false);

  const strokes = [...scene.stage.frame(), ...scene.stage.frame()];

  expect(textIn(strokes, "4:07")).toBeUndefined();
});
