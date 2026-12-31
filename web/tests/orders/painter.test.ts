// @vitest-environment happy-dom
import { beforeEach, describe, expect, test } from "vitest";
import type { Place, Places } from "../../src/orders/layout.ts";
import { createPainter, type PainterOptions, type Picture } from "../../src/orders/painter.ts";
import type { Row } from "../../src/orders/rows.ts";
import { theme } from "../../src/theme.ts";
import { row, stroke } from "./build.ts";
import { barsUntil, createFakeChart, type FakeChart, type Painted, PANE, xOf } from "./fake_chart.ts";

const empty: Picture = { rows: [], tints: [], places: new Map(), strong: null, isPale: false };
let chart: FakeChart;

beforeEach(() => {
  chart = createFakeChart();
});

/** Paints one picture; `ratio` is the pixel density of the screen. */
function paint(picture: Partial<Picture>, ratio = 1, chipsAt: PainterOptions["chipsAt"] = "right"): Painted {
  const series = chart.chart.addSeries({} as never);
  const textOf = (ticks: number): string => (ticks / 4).toFixed(2);
  const painter = createPainter({ chart, chipsAt, picture: () => ({ ...empty, ...picture }), textOf });
  series.attachPrimitive(painter);
  return chart.paint(ratio);
}

/** A stop that waits for its entry. */
const waiting = row({ strokes: [stroke(27614, { dash: "dashed", isThin: true })] });

const placed = (key: string, values: Partial<Place>): Places =>
  new Map([[key, { lineY: 344, y: 356, side: 1, edge: null, isApart: false, isAboveLast: false, ...values }]]);

describe("lines", () => {
  test("an order is a solid line across the whole pane in the colour of its role", () => {
    const { drawn } = paint({ rows: [row()] });

    expect(drawn).toHaveLength(1);
    expect(drawn[0]).toMatchObject({ kind: "line", colour: theme.stop, dash: [], alpha: 1 });
    expect(drawn[0]?.points.map(([x]) => x)).toEqual([0, PANE.width]);
  });

  test.each([1, 2, 1.5])("lies exactly on physical pixels at a density of %s", (ratio) => {
    const { drawn } = paint({ rows: [row(), row({ key: "thin", strokes: [stroke(27640, { isThin: true })] })] }, ratio);

    for (const { points, width } of drawn) {
      const top = (points[0]?.[1] ?? 0) - width / 2;
      expect(Number.isInteger(top)).toBe(true);
      expect(Number.isInteger(width)).toBe(true);
    }
    const farthest = Math.max(...drawn.map(({ points }) => points[0]?.[1] ?? 0));
    expect(Math.abs(farthest - 344 * ratio)).toBeLessThanOrEqual(1);
  });

  test("what is only wished is dashed, what is in between dotted, both are thinner on a sharp screen", () => {
    const rows = [row({ strokes: [stroke(27614), stroke(27620, { dash: "dashed", isThin: true }), stroke(27622, { dash: "dotted", isThin: true })] })];

    const [order, wish, open] = paint({ rows }, 2).drawn;

    expect(wish?.dash).not.toEqual([]);
    expect(open?.dash).not.toEqual(wish?.dash);
    expect(wish?.width).toBeLessThan(order?.width ?? 0);
  });

  test("the line under the pointer is stronger than the others", () => {
    const rows = [row(), row({ key: "target-11", tone: "target", strokes: [stroke(27671)] })];

    const { drawn } = paint({ rows, strong: "stop-12" });

    const widthOf = (colour: string): number | undefined => drawn.find((line) => line.colour === colour)?.width;
    expect(widthOf(theme.stop)).toBeGreaterThan(widthOf(theme.target) ?? 0);
  });

  test("where it may not be dropped the wished line has the colour of an alarm, the order keeps its own", () => {
    const strokes = [stroke(27614), stroke(27660, { dash: "dashed", label: "hollow" })];

    const { drawn } = paint({ rows: [row({ tone: "target", state: "wrong", strokes })] });

    expect(drawn.map(({ colour }) => colour)).toEqual([theme.target, theme.alarm]);
  });

  test("all is paler while orders cannot be changed", () => {
    const { drawn } = paint({ rows: [row()], isPale: true });

    expect(drawn[0]?.alpha).toBeLessThan(0.6);
  });

  const entry = row({ key: "entry-3", tone: "entry" });

  test.each([
    ["the entry", [entry, waiting]],
    ["the stop", [waiting, entry]],
  ])("an entry at the price of a stop that waits: both are seen, and the label is that of the entry, %s first", (_, rows) => {
    const { drawn, labels } = paint({ rows });

    expect(drawn.map(({ colour, dash }) => [colour, dash.length > 0])).toEqual([[theme.entry, false], [theme.stop, true]]);
    expect(labels.map(({ back }) => back)).toEqual([theme.entry]);
  });

  test("of two solid lines at one price the one drawn last is seen, and the label is its own", () => {
    const { drawn, labels } = paint({ rows: [row(), entry] });

    expect(drawn.at(-1)?.colour).toBe(theme.entry);
    expect(labels.map(({ back }) => back)).toEqual([theme.entry]);
  });

  test("a line outside of the visible prices is not drawn, nor is anything on an empty chart", () => {
    const outside = paint({ rows: [row({ strokes: [stroke(27800), stroke(27500)] })] });
    chart.setBars([]);
    const nowhere = paint({ rows: [row()], tints: [{ from: 27640, to: 27614, tone: "stop" }] });

    expect(outside).toEqual({ drawn: [], labels: [] });
    expect(nowhere).toEqual({ drawn: [], labels: [] });
  });
});

describe("prices on the axis", () => {
  test("an order at the broker has a filled label, a wish a dark one with coloured digits", () => {
    const strokes = [stroke(27614), stroke(27620, { dash: "dashed", label: "hollow" })];

    const { labels } = paint({ rows: [row({ strokes })] });

    expect(labels).toHaveLength(2);
    expect(labels).toContainEqual({ text: "6903.50", y: 344, front: theme.ground, back: theme.stop });
    expect(labels).toContainEqual({ text: "6905.00", y: 320, front: theme.stop, back: theme.key });
  });

  const wish = row({ key: "draft", tone: "entry", strokes: [stroke(27614, { dash: "dashed", label: "hollow" })] });

  test.each([
    ["one that works, before it", (): readonly Row[] => [wish, row()]],
    ["one that works, after it", (): readonly Row[] => [row(), wish]],
    ["one that waits, before it", (): readonly Row[] => [wish, waiting]],
    ["one that waits, after it", (): readonly Row[] => [waiting, wish]],
  ])("a price is said once, and an order at the broker goes before a wish: %s", (_, rows) => {
    const { labels } = paint({ rows: rows() });

    expect(labels.map(({ text, back }) => [text, back])).toEqual([["6903.50", theme.stop]]);
  });

  test("neither a line without a label nor one outside of the pane has a price there", () => {
    const strokes = [stroke(27633, { label: "none" }), stroke(27800), stroke(27500)];

    expect(paint({ rows: [row({ strokes })] }).labels).toEqual([]);
  });

  test("no label is filled while orders cannot be changed", () => {
    expect(paint({ rows: [row()], isPale: true }).labels[0]).toMatchObject({ front: theme.stop, back: theme.key });
  });

  test("the library gets the same list as long as there are not more labels than before", () => {
    let rows = [row(), row({ key: "target-11", strokes: [stroke(27671)] })];
    const painter = createPainter({ chart, chipsAt: "right", picture: () => ({ ...empty, rows }), textOf: String });
    painter.updateAllViews?.();
    const before = painter.priceAxisViews?.();

    rows = [row({ strokes: [stroke(27620)] })];
    painter.updateAllViews?.();

    expect(painter.priceAxisViews?.()).toBe(before);
    expect(before?.map((view) => [view.text(), view.visible?.()])).toEqual([
      ["27620", true],
      ["", false],
    ]);
  });
});

describe("from a chip to its line", () => {
  test("a chip that lies beside its line needs no connection", () => {
    expect(paint({ rows: [row()], places: placed("stop-12", {}) }).drawn).toHaveLength(1);
  });

  test("a chip that was pushed away is connected with its line, right of the chip", () => {
    const { drawn } = paint({ rows: [row()], places: placed("stop-12", { y: 384, isApart: true }) });

    const [, leader] = drawn;
    expect(leader).toMatchObject({ kind: "line", colour: theme.stop, dash: [] });
    const [start, end] = leader?.points ?? [];
    expect(start?.[1]).toBe(384);
    expect(end?.[1]).toBe(344);
    expect(start?.[0]).toBeGreaterThan(PANE.width - 40);
    expect(end?.[0]).toBeGreaterThan(start?.[0] ?? PANE.width);
  });

  test("where the chips lie at the left edge, the connection is left of them", () => {
    const { drawn } = paint({ rows: [row()], places: placed("stop-12", { y: 384, isApart: true }) }, 1, "left");

    const [start, end] = drawn[1]?.points ?? [];
    expect([start?.[1], end?.[1]]).toEqual([384, 344]);
    expect(start?.[0]).toBeLessThan(40);
    expect(end?.[0]).toBeLessThan(start?.[0] ?? 0);
    expect(end?.[0]).toBeGreaterThanOrEqual(0);
  });

  test("nothing leads to a line that cannot be seen", () => {
    const rows = [row({ strokes: [stroke(27500)] })];

    expect(paint({ rows, places: placed("stop-12", { lineY: 800, y: 389, edge: "down" }) }).drawn).toEqual([]);
  });
});

describe("areas of risk and profit", () => {
  test("reach from the newest bar to the right edge, between the two prices", () => {
    const { drawn } = paint({ tints: [{ from: 27648, to: 27631, tone: "stop" }] });

    expect(drawn).toHaveLength(1);
    expect(drawn[0]).toMatchObject({ kind: "box", colour: theme.stop, points: [[xOf(0), 208], [PANE.width, 276]] });
    expect(drawn[0]?.alpha).toBeLessThan(0.25);
  });

  test("lie behind the lines, whichever price is the upper one", () => {
    const { drawn } = paint({ rows: [row()], tints: [{ from: 27648, to: 27682, tone: "target" }] });

    expect(drawn.map(({ kind }) => kind)).toEqual(["box", "line"]);
    expect(drawn[0]?.points).toEqual([[xOf(0), 72], [PANE.width, 208]]);
  });

  test("begin at the bar before when the newest one is not on the chart yet", () => {
    const { timeScale } = chart.chart;
    const newest = barsUntil(10).at(-1)?.time;
    const scale = timeScale();
    chart.chart.timeScale = () => ({ ...scale, timeToCoordinate: (time) => (time === newest ? null : scale.timeToCoordinate(time)) });

    const { drawn } = paint({ tints: [{ from: 27648, to: 27631, tone: "stop" }] });

    expect(drawn[0]?.points[0]).toEqual([xOf(1), 208]);
  });
});
