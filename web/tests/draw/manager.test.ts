// @vitest-environment happy-dom
import { type SceneItem, VERSION } from "lightweight-charts-drawing";
import { afterEach, expect, test, vi } from "vitest";
import type { Drawing } from "../../src/draw/drawing.ts";
import { fromLibrary, toLibrary } from "../../src/draw/library.ts";
import { rememberLook } from "../../src/draw/looks.ts";
import { createSurface, PRIVATE_MEMBERS, REVIEWED_VERSION, type Surface } from "../../src/draw/manager.ts";
import { theme } from "../../src/theme.ts";
import { barsFrom, createFakeChart, type FakeChart, PANE, SPACING, TICK } from "./fake_chart.ts";
import { click, drag, hover, lift, press, touch } from "./pointer.ts";
import { at, drawingOf, line, TEN } from "./samples.ts";

const GRID = { tickSize: TICK, decimals: 2 };
const FRIDAY = { date: "2027-01-08", open: 1_799_362_800, close: 1_799_445_600, rthOpen: 1_799_418_600, rthClose: 1_799_442_900 };
const MONDAY = { date: "2027-01-11", open: 1_799_622_000, close: 1_799_704_800, rthOpen: 1_799_677_800, rthClose: 1_799_702_100 };

const opened: Surface[] = [];

function open(chart: FakeChart = createFakeChart(barsFrom(TEN, 40), [FRIDAY, MONDAY]), report = vi.fn()) {
  const surface = createSurface(chart, { hours: () => "all", grid: () => GRID, report });
  opened.push(surface);
  return { chart, surface, manager: surface.manager, report };
}

afterEach(() => {
  for (const surface of opened.splice(0)) surface.dispose();
  localStorage.clear();
});

/** The x of the bar at an index and the y of a price, as the fake chart has them. */
const x = (chart: FakeChart, index: number): number => chart.chart.timeScale().logicalToCoordinate(index as never) ?? 0;
const y = (chart: FakeChart, ticks: number): number => chart.yOf(ticks) ?? 0;
const drawn = (surface: Surface): readonly Drawing[] => surface.manager.drawings().map((item) => fromLibrary(item, TICK));
const show = (surface: Surface, ...drawings: readonly Drawing[]): void => {
  surface.manager.importJSON(drawings.map((drawing) => toLibrary(drawing, TICK)));
};
const painted = (surface: Surface): readonly SceneItem[] =>
  surface.manager.scenes(PANE.width, PANE.height).flatMap(({ scene }) => scene);

test("the installed drawing library is the one whose private members were reviewed", () => {
  const { manager } = open();

  expect(VERSION).toBe(REVIEWED_VERSION);
  for (const name of PRIVATE_MEMBERS) expect(manager, name).toHaveProperty(name);
});

test("two clicks make a line, and the tool is put away", () => {
  const { chart, surface, manager } = open();
  manager.setTool("trend-line");

  click(chart, x(chart, 5), y(chart, 27_640));
  click(chart, x(chart, 9), y(chart, 27_652));

  expect(drawn(surface)[0]?.points).toEqual([at(5, 27_640), at(9, 27_652)]);
  expect(manager.tool()).toBeNull();
  expect(manager.selection()).toHaveLength(1);
});

test("a new drawing gets the look the trader chose last for its kind", () => {
  rememberLook("horizontal-line", { color: "pink", width: 3, isDashed: true });
  const { chart, surface, manager } = open();
  manager.setTool("horizontal-line");

  click(chart, 300, 100);

  expect(drawn(surface)[0]?.look).toEqual({ color: "pink", width: 3, isDashed: true });
});

test("a point to the right of the last bar counts the hours of the exchange, not the clock", () => {
  const lastBars = barsFrom(FRIDAY.close - 10 * 300, 10);
  const { chart, surface, manager } = open(createFakeChart(lastBars, [FRIDAY, MONDAY]));
  manager.setTool("horizontal-ray");

  click(chart, x(chart, 9) + 3 * SPACING, 100);

  expect(drawn(surface)[0]?.points[0]?.time).toBe(MONDAY.open + 2 * 300);
});

test("shift takes the nearest of open, high, low and close", () => {
  const { chart, surface, manager } = open();
  manager.setTool("trend-line");

  click(chart, x(chart, 5), y(chart, 27_648), { shiftKey: true });
  click(chart, x(chart, 9), y(chart, 27_620), { shiftKey: true });

  expect(drawn(surface)[0]?.points).toEqual([at(5, 27_646), at(9, 27_630)]);
});

test("shift in the future takes a price of the last bar and leaves the point where it is", () => {
  const { chart, surface, manager } = open();
  manager.setTool("horizontal-ray");

  click(chart, x(chart, 44), y(chart, 27_648), { shiftKey: true });

  expect(drawn(surface)[0]?.points).toEqual([at(44, 27_646)]);
});

test("alt keeps 45 degrees", () => {
  const { chart, manager } = open();
  manager.setTool("trend-line");

  click(chart, x(chart, 5), y(chart, 27_640));
  click(chart, x(chart, 15), y(chart, 27_640) - 90, { altKey: true });

  const [from, to] = manager.drawings()[0]?.points ?? [];
  const rise = ((to?.price ?? 0) - (from?.price ?? 0)) * 8;
  const run = ((Number(to?.time) - Number(from?.time)) / 300) * SPACING;
  expect(rise).toBeCloseTo(run, 6);
});

test("control does nothing of its own while drawing", () => {
  const { chart, surface, manager } = open();
  manager.setTool("horizontal-ray");

  click(chart, x(chart, 5), y(chart, 27_641), { metaKey: true });

  expect(drawn(surface)[0]?.points).toEqual([at(5, 27_641)]);
});

test("the second line of a channel goes through the third click, also over a weekend", () => {
  const bars = [...barsFrom(FRIDAY.close - 20 * 300, 20), ...barsFrom(MONDAY.open, 20)];
  const { chart, surface, manager } = open(createFakeChart(bars, [FRIDAY, MONDAY]));
  manager.setTool("parallel-channel");

  click(chart, x(chart, 0), y(chart, 27_600));
  click(chart, x(chart, 30), y(chart, 27_660));
  click(chart, x(chart, 15), y(chart, 27_610));

  const [start, end, second] = drawn(surface)[0]?.points ?? [];
  expect([start?.ticks, end?.ticks]).toEqual([27_600, 27_660]);
  // The first line is at 27,630 there, so the second one runs 20 ticks below it.
  expect(second).toEqual({ time: start?.time, ticks: 27_580 });
});

test("while a drawing is held the chart neither scrolls nor changes its price scale", () => {
  const { chart, surface } = open();
  show(surface, line("one"));
  surface.manager.select(["one"]);

  press(chart, x(chart, 6), y(chart, 27_650));
  drag(chart, x(chart, 7), y(chart, 27_660));
  expect([chart.isFree(), chart.isScaleHeld(), surface.heldBy()]).toEqual([false, true, 1]);

  lift(chart, x(chart, 7), y(chart, 27_660));
  expect([chart.isFree(), chart.isScaleHeld(), surface.heldBy()]).toEqual([true, false, null]);
  expect(drawn(surface)[0]?.points).toEqual([at(1, 27_650), at(13, 27_670)]);
});

test("a press can be taken away in the middle of a drag, and the chart is free at once", () => {
  const { chart, surface } = open();
  show(surface, line("one"));
  surface.manager.select(["one"]);
  press(chart, x(chart, 6), y(chart, 27_650));
  drag(chart, x(chart, 7), y(chart, 27_660));

  surface.release();
  drag(chart, x(chart, 20), y(chart, 27_700));

  expect([chart.isFree(), chart.isScaleHeld(), surface.heldBy()]).toEqual([true, false, null]);
  expect(drawn(surface)[0]?.points[0]).toEqual(at(1, 27_650));
});

test("so is a finger that places a point, and nothing is placed", () => {
  const { chart, surface, manager } = open();
  manager.setTool("horizontal-line");
  touch(chart, "down", 300, 100);
  expect(surface.heldBy()).toBe(11);

  surface.release();
  touch(chart, "up", 320, 120);

  expect(manager.drawings()).toEqual([]);
  expect([chart.isFree(), surface.heldBy()]).toEqual([true, null]);
});

test("a half placed drawing can be dropped without putting the tool away", () => {
  const { chart, surface, manager } = open();
  manager.setTool("trend-line");
  click(chart, 300, 100);
  hover(chart, 340, 120);
  expect(surface.isPlacing()).toBe(true);
  expect(painted(surface)).not.toEqual([]);

  manager.cancelPending();

  expect(surface.isPlacing()).toBe(false);
  expect(painted(surface)).toEqual([]);
  expect(manager.tool()).toBe("trend-line");
});

test("with shift a ring shows where the point would go before the first click", () => {
  const { chart, surface, manager } = open();
  manager.setTool("trend-line");

  hover(chart, x(chart, 5), y(chart, 27_648));
  expect(painted(surface)).toEqual([]);

  hover(chart, x(chart, 5), y(chart, 27_648), { shiftKey: true });
  expect(painted(surface)).toMatchObject([{ t: "circle", cx: x(chart, 5), cy: y(chart, 27_646), stroke: theme.ink }]);
});

test("a drawing that vanishes under the pointer leaves no hand behind", () => {
  const { chart, surface, manager } = open();
  show(surface, line("one"));
  hover(chart, x(chart, 6), y(chart, 27_650));
  expect(manager.cursorAt()).toBe("pointer");

  show(surface);
  surface.forgetHover();

  expect(manager.cursorAt()).toBeNull();
  expect(manager.hoveredId()).toBeNull();
});

test("a drawing is painted after the averages and before the orders", () => {
  const chart = createFakeChart(barsFrom(TEN, 40));
  const [average, orders] = [{}, {}];
  chart.addLine({ lineVisible: true }).attachPrimitive(average);
  chart.addLine({ lineVisible: false }).attachPrimitive(orders);

  const { surface } = open(chart);

  expect(chart.primitives).toHaveLength(3);
  expect(chart.primitives[0]).toBe(average);
  expect(chart.primitives[2]).toBe(orders);
  surface.dispose();
  expect(chart.primitives).toHaveLength(2);
  expect(chart.series).toHaveLength(3);
});

test("drawings lie below the crosshair and put nothing on the axes", () => {
  const { surface, chart } = open();
  show(surface, line("one"), drawingOf("horizontal-line", [at(3, 27_650)]));

  expect(chart.primitives[0]?.paneViews?.()[0]?.zOrder?.()).toBe("normal");
  expect(surface.manager.axisViews()).toEqual({ price: [], time: [] });
});

test("a failure while painting is reported and does not reach the chart", () => {
  const { chart, surface, manager, report } = open();
  manager.setTool("trend-line");
  click(chart, 300, 100);
  hover(chart, 340, 120);
  vi.spyOn(chart.candles, "priceToCoordinate").mockImplementation(() => {
    throw new Error("no scale");
  });

  expect(painted(surface)).toEqual([]);
  expect(report).toHaveBeenCalled();
});

test("nothing is left on the chart afterwards", () => {
  const { chart, surface, manager } = open();
  show(surface, line("one"));
  manager.select(["one"]);
  press(chart, x(chart, 6), y(chart, 27_650));
  drag(chart, x(chart, 7), y(chart, 27_660));

  surface.dispose();

  expect(chart.primitives).toEqual([]);
  expect([chart.isFree(), chart.isScaleHeld()]).toEqual([true, false]);
});
