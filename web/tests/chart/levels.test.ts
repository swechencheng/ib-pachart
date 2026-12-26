// @vitest-environment happy-dom
import { type Signal, signal } from "@preact/signals";
import { afterEach, beforeEach, expect, test } from "vitest";
import { showLevels } from "../../src/chart/levels.ts";
import { createTickScale } from "../../src/chart/scale.ts";
import { LEVEL_NAMES, type Level, type LevelName } from "../../src/data/levels.ts";
import { CHIP_MARGIN } from "../../src/orders/measures.ts";
import type { LevelChoice } from "../../src/settings.ts";
import { theme } from "../../src/theme.ts";
import { at, openScene, type Scene } from "./scene.ts";
import { closeStage, type Stroke } from "./stage.ts";

const FIRST = 100;
let scene: Scene;
let levels: Signal<readonly Level[]>;
let shown: Signal<LevelChoice>;
let stop: () => void;

const choice = (isShown: (name: LevelName) => boolean): LevelChoice =>
  Object.fromEntries(LEVEL_NAMES.map((name) => [name, isShown(name)])) as Record<LevelName, boolean>;

beforeEach(() => {
  scene = openScene({ isStill: true });
  levels = signal<readonly Level[]>([]);
  shown = signal(choice(() => true));
  const { yOf } = createTickScale(scene.candles, () => 0.25);
  const textOf = (ticks: number): string => (ticks / 4).toFixed(2);
  stop = showLevels(scene, { levels, shown, yOf, textOf });
});
afterEach(closeStage);

function draw(...next: readonly Level[]): readonly Stroke[] {
  levels.value = next;
  scene.repaint();
  return scene.stage.frame();
}
/** Where the line of a level in this colour begins and ends, and how it is dashed. */
function raysIn(strokes: readonly Stroke[], colour: string): { from: unknown; to: unknown; y: number; dash: readonly number[] }[] {
  return strokes.flatMap(({ name, line, dash }, index) => {
    const [begin, end] = [strokes[index - 2], strokes[index - 1]];
    if (name !== "stroke" || line !== colour || begin?.name !== "moveTo" || end?.name !== "lineTo") return [];
    return [{ from: begin.args[0], to: end.args[0], y: Number(begin.args[1]), dash }];
  });
}
const yOf = (ticks: number): number => scene.candles.priceToCoordinate(ticks / 4) ?? Number.NaN;
const xOf = (index: number): number => scene.chart.timeScale().timeToCoordinate(at(index) as never) ?? Number.NaN;
const textsIn = (strokes: readonly Stroke[]): Stroke[] =>
  strokes.filter(({ name, args }) => name === "fillText" && /^(Yesterday|Today) /.test(String(args[0])));

test("a level is a line from the bar that made it to the right edge of the pane, behind the candles", () => {
  const strokes = draw({ name: "todayHigh", price: 28_030, since: at(170) });

  const [ray] = raysIn(strokes, theme.today);
  expect(Math.abs(Number(ray?.from) - xOf(170))).toBeLessThanOrEqual(0.5);
  expect(ray?.to).toBe(scene.chart.paneSize().width);
  expect(Math.abs(Number(ray?.y) - yOf(28_030))).toBeLessThanOrEqual(1);
  expect(ray?.dash).toEqual([]);
  const line = strokes.findIndex(({ name, line: colour }) => name === "stroke" && colour === theme.today);
  const candle = strokes.findIndex(({ name, fill }) => name === "fillRect" && [theme.up, theme.down].some((own) => own === fill));
  expect(line).toBeLessThan(candle);
});

test("yesterday is violet and today amber; the close and the open can be told from high and low", () => {
  const since = at(180);
  const strokes = draw(
    { name: "yesterdayHigh", price: 28_032, since },
    { name: "yesterdayLow", price: 28_008, since },
    { name: "yesterdayClose", price: 28_016, since },
    { name: "todayLow", price: 28_004, since },
    { name: "todayOpen", price: 28_020, since },
  );

  const [high, low, close] = raysIn(strokes, theme.yesterday);
  const [today, open] = raysIn(strokes, theme.today);
  expect([high?.dash, low?.dash, today?.dash]).toEqual([[], [], []]);
  expect(close?.dash).not.toEqual([]);
  expect(open?.dash).not.toEqual([]);
  expect(open?.dash).not.toEqual(close?.dash);
});

test("a level of a bar that has left the picture on the left begins at the edge", () => {
  const [ray] = raysIn(draw({ name: "yesterdayLow", price: 28_010, since: at(FIRST + 1) }), theme.yesterday);

  expect(ray?.from).toBe(0);
});

test("a level above or below the visible prices is not drawn", () => {
  const since = at(180);
  const strokes = draw({ name: "yesterdayHigh", price: 29_000, since }, { name: "yesterdayLow", price: 27_000, since });

  expect(raysIn(strokes, theme.yesterday)).toHaveLength(0);
});

test("a switch in the header takes a level away and brings it back at once", () => {
  draw({ name: "todayHigh", price: 28_030, since: at(170) }, { name: "todayLow", price: 28_002, since: at(170) });

  shown.value = choice((name) => name !== "todayHigh");
  expect(raysIn(scene.stage.frame(), theme.today)).toHaveLength(1);

  shown.value = choice(() => true);
  expect(raysIn(scene.stage.frame(), theme.today)).toHaveLength(2);
});

test("a level tells its name and price only while the crosshair is near it", () => {
  expect(textsIn(draw({ name: "yesterdayHigh", price: 28_030, since: at(170) }))).toHaveLength(0);

  scene.point(300, yOf(28_030) + 4);
  const [text] = textsIn(scene.stage.frame());
  expect(text?.args[0]).toBe("Yesterday high 7007.50");
  expect(text?.fill).toBe(theme.yesterday);
  // It ends just before the keys of the orders, which lie beside the axis.
  const room = scene.chart.paneSize().width - Number(text?.args[1]);
  expect(room).toBeGreaterThanOrEqual(CHIP_MARGIN);
  expect(room).toBeLessThan(CHIP_MARGIN + 10);
  expect(Number(text?.args[2])).toBeLessThan(yOf(28_030));

  scene.point(300, yOf(28_030) + 7);
  expect(textsIn(scene.stage.frame())).toHaveLength(0);

  scene.point(300, yOf(28_030));
  expect(textsIn(scene.stage.frame())).toHaveLength(1);
  scene.leave();
  expect(textsIn(scene.stage.frame())).toHaveLength(0);
});

test("two levels under the crosshair are both told, the higher one above the other", () => {
  const since = at(170);
  draw({ name: "todayHigh", price: 28_020, since }, { name: "yesterdayHigh", price: 28_020.5, since });
  scene.point(300, yOf(28_020));

  const texts = textsIn(scene.stage.frame());

  expect(texts.map(({ args }) => String(args[0]).replace(/ [\d.]+$/, "")).toSorted()).toEqual(["Today high", "Yesterday high"]);
  const heightOf = (name: string): number => Number(texts.find(({ args }) => String(args[0]).startsWith(name))?.args[2]);
  expect(heightOf("Today high") - heightOf("Yesterday high")).toBeGreaterThanOrEqual(14);
  expect(heightOf("Today high")).toBeLessThan(yOf(28_020.5));
});

/** Where the name of a level is when the crosshair is on its line, seen from the line: negative is above it. */
function nameFrom(price: number): number {
  draw({ name: "todayHigh", price, since: at(170) });
  scene.point(300, yOf(price));
  const [text] = textsIn(scene.stage.frame());
  return Number(text?.args[2]) - yOf(price);
}

test("the name is on the side of the market, for the chips of the orders are on the other side of a line", () => {
  scene.candles.priceScale().setVisibleRange({ from: 6990, to: 7020 });
  const { high, low } = scene.last();

  expect(nameFrom(high + 25)).toBeGreaterThan(0);
  expect(nameFrom(low - 25)).toBeLessThan(0);
});

test("the name does not hide the newest bar", () => {
  const { high, low } = scene.last();

  expect(nameFrom(high + 1)).toBeLessThan(0);
  expect(nameFrom(low - 1)).toBeGreaterThan(0);
});

test("near the lower edge the name is above the line, however near the newest bar is", () => {
  scene.candles.priceScale().setVisibleRange({ from: 7006, to: 7016 });
  const { height } = scene.chart.paneSize();

  expect(nameFrom(Number(scene.candles.coordinateToPrice(height - 4)) * 4)).toBeLessThan(0);
});

test("near the upper edge the name is under the line", () => {
  scene.candles.priceScale().setVisibleRange({ from: 7000, to: 7007 });
  const [top] = [Number(scene.candles.coordinateToPrice(6)) * 4];
  draw({ name: "todayHigh", price: top, since: at(170) });
  scene.point(300, 6);

  const [text] = textsIn(scene.stage.frame());

  expect(Number(text?.args[2])).toBeGreaterThan(6);
});

test("an empty chart has no levels", () => {
  scene.store.reset([], false);

  expect(raysIn(draw({ name: "todayHigh", price: 28_030, since: at(170) }), theme.today)).toHaveLength(0);
});

test("after the end there are no levels and nobody listens to the switches", () => {
  draw({ name: "todayHigh", price: 28_030, since: at(170) });
  stop();
  scene.settle();

  shown.value = choice(() => false);
  expect(scene.stage.waiting()).toBe(0);

  expect(raysIn(draw({ name: "todayHigh", price: 28_030, since: at(170) }), theme.today)).toHaveLength(0);
});
