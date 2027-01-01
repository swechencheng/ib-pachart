// @vitest-environment happy-dom
import { type Signal, signal } from "@preact/signals";
import { afterEach, beforeEach, expect, test } from "vitest";
import { showBarCount } from "../../src/chart/bar_count.ts";
import { createTickScale } from "../../src/chart/scale.ts";
import { SessionIndex } from "../../src/data/sessions.ts";
import { theme } from "../../src/theme.ts";
import { bar, closes } from "../data/build.ts";
import { at, openScene, prices, type Scene, TICK } from "./scene.ts";
import { closeStage, type Stroke } from "./stage.ts";

/** Two sessions of 276 bars. Their regular hours are the bars 20 to 100. */
const [DAY, FIRST, COUNT] = [288, 20, 81];
const calendar = new SessionIndex(
  [0, DAY].map((open) => [`from ${open}`, at(open), at(open + 276), at(open + FIRST), at(open + FIRST + COUNT)]),
);
/** The newest bar is number 70. */
const LENGTH = FIRST + 70;
/** The place of the bar with this number. */
const indexOf = (number: number): number => FIRST + number - 1;

let scene: Scene;
let isShown: Signal<boolean>;
let stop: () => void;

beforeEach(() => {
  scene = openScene({ isStill: true, length: LENGTH, size: 500 });
  isShown = signal(true);
  const { yOf } = createTickScale(scene.candles, () => TICK);
  stop = showBarCount(scene, { sessions: signal(calendar), isShown, yOf });
});
afterEach(closeStage);

interface Label {
  readonly number: number;
  readonly x: number;
  /** The line on which the digits stand. */
  readonly y: number;
}
/** The axes have the same grey, on canvases of their own. */
function isLabel({ name, fill, canvas }: Stroke): boolean {
  const { width, height } = scene.chart.paneSize();
  return name === "fillText" && fill === theme.inkSoft && canvas.width === width && canvas.height === height;
}
const labelsIn = (strokes: readonly Stroke[]): readonly Label[] =>
  strokes.filter(isLabel).map(({ args: [text, x, y] }) => ({ number: Number(text), x: Number(x), y: Number(y) }));

function draw(): readonly Label[] {
  scene.repaint();
  return labelsIn(scene.stage.frame());
}
const numbers = (): readonly number[] => draw().map(({ number }) => number);
function labelOf(number: number): Label {
  const found = draw().find((label) => label.number === number);
  if (found === undefined) throw new Error(`bar ${number} has no number`);
  return found;
}
/** Makes a bar and the gap beside it so wide. */
function zoom(spacing: number): void {
  scene.chart.timeScale().applyOptions({ barSpacing: spacing });
  scene.settle();
}
const multiples = (step: number, last: number): number[] => Array.from({ length: Math.floor(last / step) }, (_, index) => (index + 1) * step);
/** A whole day and the one after it, up to the end of its regular hours. */
function showTwoDays(): void {
  scene.store.reset([...closes(at(0), prices(276)), ...closes(at(DAY), prices(FIRST + COUNT))], false);
  scene.settle();
}
/** As thin as the chart lets the bars become. */
const zoomOut = (): void => zoom(0);
const yOf = (ticks: number): number => scene.candles.priceToCoordinate(ticks * TICK) ?? Number.NaN;
const xOf = (index: number): number => scene.chart.timeScale().timeToCoordinate(at(index) as never) ?? Number.NaN;

test("every second bar has its number, up to the running one", () => {
  const shown = numbers();

  expect(shown.length).toBeGreaterThan(20);
  expect(shown).toEqual(multiples(2, 70).slice(-shown.length));
});

test("the count begins with the regular hours and ends with them", () => {
  scene.store.reset(closes(at(0), prices(130)), false);

  zoom(4);

  expect(numbers()).toEqual(multiples(6, COUNT));
});

test("each day is counted from its beginning", () => {
  const regular = (open: number, length: number) => closes(at(open + FIRST), prices(length));
  scene.store.reset([...regular(0, COUNT), ...regular(DAY, 9)], false);
  scene.settle();

  const shown = numbers();

  expect(shown.slice(shown.indexOf(78))).toEqual([78, 80, 2, 4, 6, 8]);
});

test("beside a hole in the bars the numbers do not get closer to each other", () => {
  const isThere = (number: number): boolean => number < 11 || number > 13;
  scene.store.reset(closes(at(FIRST), prices(40)).filter((_, index) => isThere(index + 1)), false);
  scene.settle();

  expect(numbers().slice(0, 7)).toEqual([2, 4, 6, 8, 10, 16, 18]);
});

test("a number stands just below the low of its bar", () => {
  const labels = draw();

  expect(labels.length).toBeGreaterThan(20);
  for (const { number, x, y } of labels) {
    const low = scene.store.bars[indexOf(number)]?.low ?? Number.NaN;
    expect(Math.abs(x - xOf(indexOf(number)))).toBeLessThanOrEqual(0.5);
    expect(y - yOf(low)).toBeGreaterThan(8);
    expect(y - yOf(low)).toBeLessThan(16);
  }
});

test("the number moves with the low of the running bar", () => {
  const distance = (): number => labelOf(70).y - yOf(scene.last().low);
  const before = distance();
  const { time, open, high, low } = scene.last();

  scene.store.put([bar(time, open, high, low - 60, low - 60)]);
  scene.settle();

  expect(Math.abs(distance() - before)).toBeLessThanOrEqual(1);
});

test.each([
  [9, 2],
  [8, 6],
  [6, 6],
  [2, 12],
])("while a bar is %i pixels wide, one of %i has a number", (spacing, step) => {
  zoom(spacing);

  const shown = numbers();

  expect(shown.length).toBeGreaterThan(4);
  expect(shown).toEqual(multiples(step, 70).slice(-shown.length));
});

test("however far the trader zooms out, each of the days in the picture has its numbers", () => {
  showTwoDays();

  zoomOut();

  const shown = numbers();
  expect(shown.slice(-3)).toEqual([24, 48, 72]);
  expect(shown).toEqual([...multiples(24, COUNT), ...multiples(24, COUNT)].slice(-shown.length));
  expect(shown.length).toBeGreaterThan(3);
});

test("the numbers never touch each other", () => {
  showTwoDays();
  for (let spacing = 1; spacing <= 16; spacing += 0.25) {
    zoom(spacing);
    const places = draw().map(({ x }) => x);
    expect(places.length, `at ${spacing} pixels`).toBeGreaterThan(4);
    const distances = places.slice(1).map((x, index) => x - (places[index] ?? 0));
    expect(Math.min(...distances), `at ${spacing} pixels`).toBeGreaterThanOrEqual(16);
  }
});

test("a number that is wider than its bar clears the lower bars beside it, too", () => {
  const deep = 27_900;
  scene.store.put([bar(at(indexOf(37)), 28_000, 28_000, deep, deep)]);

  zoom(6);
  expect(labelOf(36).y).toBeGreaterThan(yOf(deep));

  zoom(9);
  expect(labelOf(36).y).toBeLessThan(yOf(deep));
});

test("the numbers lie behind the candles", () => {
  scene.repaint();
  const strokes = scene.stage.frame();

  const candle = strokes.findIndex(({ name, fill }) => name === "fillRect" && [theme.up, theme.down].some((own) => own === fill));
  expect(strokes.findIndex(isLabel)).toBeGreaterThan(-1);
  expect(strokes.findIndex(isLabel)).toBeLessThan(candle);
});

test("the switch works at once", () => {
  isShown.value = false;
  const strokes = scene.stage.frame();
  expect(strokes.length).toBeGreaterThan(0);
  expect(labelsIn(strokes)).toEqual([]);

  isShown.value = true;
  expect(labelsIn(scene.stage.frame()).length).toBeGreaterThan(20);
});

test("an empty chart has nothing to count", () => {
  scene.store.reset([], false);
  scene.settle();

  expect(numbers()).toEqual([]);
});

test("nothing is left behind", () => {
  expect(numbers().length).toBeGreaterThan(20);

  stop();

  expect(numbers()).toEqual([]);
  scene.settle();
  expect(scene.stage.waiting()).toBe(0);
  isShown.value = false;
  expect(scene.stage.waiting()).toBe(0);
});
