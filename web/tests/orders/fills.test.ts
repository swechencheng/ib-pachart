// @vitest-environment happy-dom
import { beforeEach, describe, expect, test } from "vitest";
import { createFillPainter, type FillPainter } from "../../src/orders/fill_painter.ts";
import { type FillMark, fillMarks } from "../../src/orders/fills.ts";
import { timeText } from "../../src/format.ts";
import type { Fill } from "../../src/protocol.ts";
import { theme } from "../../src/theme.ts";
import { CONTRACT, MES } from "../fake_page.ts";
import { fill } from "./build.ts";
import { barsUntil, createFakeChart, type FakeChart, xOf } from "./fake_chart.ts";

const marksOf = (...fills: readonly Fill[]): readonly FillMark[] => fillMarks(fills, CONTRACT.id, MES);

describe("marks from fills", () => {
  test("a mark belongs to the bar in which the fill happened and says all about it", () => {
    const [mark] = marksOf(fill("a", 1, 27633, { time: 3010, quantity: 2 }));

    expect(mark).toEqual({ bar: 3000, price: 27633, side: 1, isClosing: false, texts: [`${timeText(3010)} Bought 2 at 6908.25`] });
  });

  test.each(["stop", "target", "exit"] as const)("a fill of the role %s closes", (role) => {
    expect(marksOf(fill("a", -1, 27614, { role }))[0]?.isClosing).toBe(true);
  });

  test("the parts of an order at one price are one mark", () => {
    const parts = [fill("a", 1, 27633), fill("b", 1, 27633, { quantity: 2, time: 3012 })];

    expect(marksOf(...parts).map(({ texts }) => texts)).toEqual([[`${timeText(3010)} Bought 3 at 6908.25`]]);
  });

  test("fills at the same price some minutes apart are listed below each other", () => {
    const [mark, ...others] = marksOf(fill("a", 1, 27633), fill("b", 1, 27633, { time: 3200 }));

    expect(others).toEqual([]);
    expect(mark?.texts).toEqual([`${timeText(3010)} Bought 1 at 6908.25`, `${timeText(3200)} Bought 1 at 6908.25`]);
  });

  test("another price, side, bar or purpose is another mark; another contract is none", () => {
    const marks = marksOf(
      fill("a", 1, 27633),
      fill("b", 1, 27634),
      fill("c", -1, 27633),
      fill("d", 1, 27633, { time: 3310 }),
      fill("e", 1, 27633, { role: "stop" }),
      fill("f", 1, 27633, { contractId: 7 }),
    );

    expect(marks).toHaveLength(5);
  });
});

describe("triangles on the chart", () => {
  let chart: FakeChart;
  let painter: FillPainter;
  let marks: readonly FillMark[];

  beforeEach(() => {
    chart = createFakeChart(barsUntil(10)); // the newest bar starts at 5700
    marks = marksOf(fill("a", 1, 27633, { time: 5710 }), fill("b", -1, 27640, { time: 5410, role: "target" }));
    painter = createFillPainter({ chart, marks: () => marks });
    chart.chart.addSeries({} as never).attachPrimitive(painter.primitive);
  });

  test("a buy points up to its price from below, a sell down to it from above", () => {
    const [buy, sell] = chart.paint().drawn.filter(({ kind }) => kind === "shape");

    const [tip, ...foot] = buy?.points ?? [];
    expect(tip).toEqual([xOf(0), 268]);
    expect(foot.every(([, y]) => y > 268)).toBe(true);
    const [sellTip, ...top] = sell?.points ?? [];
    expect(sellTip).toEqual([xOf(1), 240]);
    expect(top.every(([, y]) => y < 240)).toBe(true);
  });

  test("green for buys and red for sells; what closes is hollow", () => {
    const { drawn } = chart.paint();

    const fillsOf = drawn.filter(({ kind }) => kind === "shape").map(({ colour }) => colour);
    const edges = drawn.filter(({ kind }) => kind === "line").map(({ colour }) => colour);
    expect(fillsOf).toEqual([theme.target, theme.ground]);
    expect(edges).toContain(theme.stop);
  });

  test("a fill whose bar is not on the chart has no mark", () => {
    marks = marksOf(fill("a", 1, 27633, { time: 9000 }), fill("b", 1, 27900, { time: 5710 }));

    expect(chart.paint().drawn).toEqual([]);
  });

  test("a new fill is marked also while the scale stands still", () => {
    marks = [];
    chart.paint();
    chart.holdScale();

    marks = marksOf(fill("a", 1, 27633, { time: 5710 }));

    expect(chart.paint().drawn.filter(({ kind }) => kind === "shape")).toHaveLength(1);
    expect(painter.at(xOf(0), 272)).not.toBeNull();
  });

  test("the pointer finds a mark on it and around it, but not beside it", () => {
    chart.paint();
    const x = xOf(0);

    expect(painter.at(x, 272)?.mark.price).toBe(27633);
    expect(painter.at(x + 5, 278)?.mark.price).toBe(27633);
    expect(painter.at(x + 14, 272)).toBeNull();
    expect(painter.at(x, 260)).toBeNull();
    expect(painter.at(xOf(1), 235)?.mark.price).toBe(27640);
  });

  test("of two marks beside each other the nearer one is meant", () => {
    marks = marksOf(fill("a", 1, 27633, { time: 5710 }), fill("b", 1, 27633, { time: 5410 }));
    chart.paint();

    expect(painter.at(xOf(0) - 3, 272)?.mark.bar).toBe(5700);
    expect(painter.at(xOf(1) + 3, 272)?.mark.bar).toBe(5400);
  });
});
