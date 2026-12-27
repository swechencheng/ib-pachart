// @vitest-environment happy-dom
import { makeCoords, type SceneItem } from "lightweight-charts-drawing";
import { expect, test, vi } from "vitest";
import type { Drawing } from "../../src/draw/drawing.ts";
import { toLibrary } from "../../src/draw/library.ts";
import { type PaintState, paintDrawings } from "../../src/draw/painter.ts";
import { FIGURES, theme } from "../../src/theme.ts";
import { barsFrom, createFakeChart, type FakeChart, PANE, TICK } from "./fake_chart.ts";
import { ALL_KINDS, at, drawingOf, line, TEN } from "./samples.ts";

const GRID = { tickSize: TICK, decimals: 2 };
const NOTHING: PaintState = { drawings: [], selection: [], hovered: null, isArmed: false };

function paint(drawings: readonly Drawing[], state: Partial<PaintState> = {}, chart: FakeChart = createFakeChart(barsFrom(TEN, 40))) {
  const report = vi.fn();
  const { timeScale, coords } = {
    timeScale: chart.chart.timeScale(),
    coords: makeCoords(chart.chart, chart.candles, () => [], () => []),
  };
  coords.timeToX = (time) => {
    const index = chart.bars.bars.findIndex((bar) => bar.time === time);
    return index < 0 ? null : timeScale.logicalToCoordinate(index as never);
  };
  const inLibrary = drawings.map((drawing) => toLibrary(drawing, TICK));
  const scene = paintDrawings({ ...NOTHING, drawings: inLibrary, ...state }, PANE, { coords, grid: GRID, report });
  return { scene, report, items: flat(scene), texts: textsOf(scene) };
}

const flat = (scene: readonly SceneItem[]): readonly SceneItem[] =>
  scene.flatMap((item) => (item.t === "group" ? flat(item.items) : [item]));
const textsOf = (scene: readonly SceneItem[]): readonly string[] =>
  flat(scene).flatMap((item) => (item.t === "text" ? [item.text] : []));
const circles = (items: readonly SceneItem[]) => items.filter((item) => item.t === "circle");

test("every kind of drawing leaves something on the chart", () => {
  for (const drawing of ALL_KINDS) expect(paint([drawing]).items.length, drawing.kind).toBeGreaterThan(0);
});

test("a text whose words stand in the field above the chart leaves nothing, not even its frame", () => {
  const open = drawingOf("text", [at(5, 27_655)], { text: "" });

  expect(paint([open], { selection: [open.id] }).scene).toEqual([]);
});

test("a drawing without a place on the chart is not painted", () => {
  expect(paint([line("one")], {}, createFakeChart([])).scene).toEqual([]);
});

test("handles show on the selected drawing and on the one under the pointer", () => {
  const drawings = [line("one"), line("two", 27_600)];

  expect(circles(paint(drawings).items)).toHaveLength(0);
  expect(circles(paint(drawings, { selection: ["one"] }).items)).toHaveLength(2);
  expect(circles(paint(drawings, { hovered: { id: "two", anchor: -1 } }).items)).toHaveLength(2);
});

test("the handle under the pointer is filled", () => {
  const { items } = paint([line("one")], { selection: ["one"], hovered: { id: "one", anchor: 1 } });

  expect(circles(items).map((item) => (item.t === "circle" ? item.fill : ""))).toEqual([theme.ground, theme.ink]);
});

test("while a tool is armed no drawing reacts to the pointer", () => {
  expect(circles(paint([line("one")], { hovered: { id: "one", anchor: -1 }, isArmed: true }).items)).toHaveLength(0);
});

test("a locked drawing shows dots instead of handles when it is selected", () => {
  const locked = { ...line("one"), isLocked: true };

  const dots = circles(paint([locked], { selection: ["one"] }).items);

  expect(dots).toHaveLength(2);
  expect(dots.every((dot) => dot.t === "circle" && dot.fill === theme.inkSoft && (dot.r ?? 9) < 4)).toBe(true);
  expect(circles(paint([locked], { hovered: { id: "one", anchor: -1 } }).items)).toHaveLength(0);
});

test("a planned trade carries its numbers, and none of the library", () => {
  const trade = drawingOf("long-position", [at(2, 27_640), at(20, 27_640)], { exits: { stop: 19, target: 38 } });

  expect(paint([trade], { selection: [trade.id] }).texts).toEqual(["6919.50  +9.50", "6910.00  2R", "6905.25  \u22124.75"]);
});

test.each([
  ["with room every level has its price", 40, ["0", "0.5", "1", "1.5", "2"]],
  ["where the lines are too close the half levels go without", 10, ["0", "1", "2"]],
  ["and in a tiny one only the ends have a price", 5, ["0", "2"]],
])("of fib levels: %s", (_what, ticks, expected) => {
  const levels = drawingOf("fib-retracement", [at(0, 27_600), at(10, 27_600 + ticks)]);

  const { texts, items } = paint([levels]);

  expect(texts.map((text) => text.split(" ")[0])).toEqual(expected);
  expect(items.filter((item) => item.t === "line")).toHaveLength(5);
  expect(items.every((item) => item.t !== "text" || item.family === FIGURES)).toBe(true);
});

test("the prices of fib levels stand on a ground, so that no candle and no line runs through them", () => {
  const { scene } = paint([drawingOf("fib-retracement", [at(0, 27_600), at(10, 27_640)])]);
  const labels = scene.flatMap((item) => (item.t === "group" ? [item.items] : []));

  expect(labels).toHaveLength(5);
  for (const [ground, text] of labels) {
    if (ground?.t !== "rect" || text?.t !== "text") throw new Error("a label is a text on a ground");
    expect(ground.fill).toBe(theme.ground);
    expect(text.anchor).toBe("end");
    expect(ground.x + ground.w).toBeGreaterThan(text.x);
    expect(ground.x).toBeLessThan(text.x - text.text.length * 4);
  }
});

test("while a planned trade is dragged its numbers are on the tick where it would land", () => {
  const trade = toLibrary(drawingOf("short-position", [at(2, 27_640), at(20, 27_640)], { exits: { stop: 8, target: 8 } }), TICK);
  const dragged = { ...trade, style: { ...trade.style, profitLevel: 4.13 } };

  expect(paint([], { drawings: [dragged as typeof trade] }).texts[0]).toBe("6905.75  +4.25");
});

test("a drawing that cannot be painted does not take the others with it", () => {
  const broken = { ...toLibrary(line("one"), TICK), kind: "long-position", points: [{ time: TEN, price: Number.NaN }] };
  const { items, report } = paint([], { drawings: [broken as never, toLibrary(line("two"), TICK)] });

  expect(items.some((item) => item.t === "line")).toBe(true);
  expect(report).toHaveBeenCalledOnce();
});
