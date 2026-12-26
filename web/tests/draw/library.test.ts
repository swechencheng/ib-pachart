import type { Drawing as LibraryDrawing } from "lightweight-charts-drawing";
import { expect, test } from "vitest";
import { fromLibrary, isShownExactly, libraryStyle, toLibrary } from "../../src/draw/library.ts";
import { theme } from "../../src/theme.ts";
import { ALL_KINDS, at, drawingOf, line, PLAIN, TEN } from "./samples.ts";

const QUARTER = 0.25;
const moved = (drawing: LibraryDrawing, prices: readonly number[]): LibraryDrawing =>
  ({
    ...drawing,
    points: drawing.points.map((point, index) => ({ ...point, price: point.price + (prices[index] ?? 0) })),
  }) as LibraryDrawing;

test.each(ALL_KINDS.map((drawing) => [drawing.kind, drawing] as const))("a %s comes back from the library as it was", (_kind, drawing) => {
  expect(fromLibrary(toLibrary(drawing, QUARTER), QUARTER)).toEqual(drawing);
});

test("the library gets decimal prices", () => {
  expect(toLibrary(line("one", 27_641), QUARTER).points[0]).toEqual({ time: TEN, price: 6910.25 });
});

test("after a drag every price goes to the nearest tick", () => {
  const dragged = moved(toLibrary(line("one", 27_640), QUARTER), [0.13, 0.12]);

  expect(fromLibrary(dragged, QUARTER).points.map((point) => point.ticks)).toEqual([27_641, 27_660]);
});

test("a line that is moved as a whole keeps its slope, also in the middle between two ticks", () => {
  const original = toLibrary(line("one", 27_640), QUARTER);
  const noise = 1e-12;

  const [first, second] = fromLibrary(moved(original, [0.125 - noise, 0.125 + noise]), QUARTER).points;

  expect((second?.ticks ?? 0) - (first?.ticks ?? 0)).toBe(20);
});

test("stop and target of a position stay at least a tick away from the entry", () => {
  const position = toLibrary(drawingOf("long-position", [at(0, 100), at(9, 100)], { exits: { stop: 8, target: 8 } }), QUARTER);
  const squeezed = { ...position, style: { ...position.style, stopLevel: 0.01, profitLevel: 3.1 } } as LibraryDrawing;

  expect(fromLibrary(squeezed, QUARTER).exits).toEqual({ stop: 1, target: 12 });
});

test("a drawing between two ticks is not shown exactly", () => {
  const drawing = line("one");
  const inLibrary = toLibrary(drawing, QUARTER);

  expect(isShownExactly(inLibrary, drawing, QUARTER)).toBe(true);
  expect(isShownExactly(moved(inLibrary, [0.01]), drawing, QUARTER)).toBe(false);
  expect(isShownExactly(inLibrary, line("one", 27_600), QUARTER)).toBe(false);
});

test("so is a position with a stop between two ticks", () => {
  const drawing = drawingOf("short-position", [at(0, 100), at(9, 100)], { exits: { stop: 8, target: 16 } });
  const inLibrary = toLibrary(drawing, QUARTER);

  expect(isShownExactly(inLibrary, drawing, QUARTER)).toBe(true);
  expect(
    isShownExactly({ ...inLibrary, style: { ...inLibrary.style, stopLevel: 2.01 } } as LibraryDrawing, drawing, QUARTER),
  ).toBe(false);
});

test("the fib levels are the trader's five, zero at the first point, without the line across", () => {
  const style = libraryStyle("fib-retracement", { color: "lime", width: 2, isDashed: true });

  expect(style.levels?.map((level) => level.coeff)).toEqual([0, 0.5, 1, 1.5, 2]);
  expect(style.levels?.every((level) => level.visible && level.color === theme.drawLime && level.width === 2)).toBe(true);
  expect(style.levels?.every((level) => level.style === "dashed")).toBe(true);
  expect(style.reverse).toBe(true);
  expect(style.fibTrendLine?.visible).toBe(false);
});

test("no drawing puts a label on the price axis, where the orders have theirs", () => {
  for (const { kind } of ALL_KINDS) expect(libraryStyle(kind, PLAIN).showPriceLabels ?? false).toBe(false);
});

test("a channel has its two lines and a dashed one in the middle", () => {
  const { levels } = libraryStyle("parallel-channel", { color: "white", width: 3, isDashed: false });

  expect(levels?.map((level) => [level.coeff, level.width, level.style])).toEqual([
    [0, 3, "solid"],
    [0.5, 1, "dashed"],
    [1, 3, "solid"],
  ]);
});

test("a position has the colours of stop and target on this page and leaves its numbers to us", () => {
  for (const kind of ["long-position", "short-position"] as const) {
    const style = libraryStyle(kind, PLAIN);

    expect(style.stopColor).toBe(theme.stop);
    expect(style.targetColor).toBe(theme.target);
    expect(Object.values(style.positionStats ?? {})).toEqual(Array(13).fill(false));
  }
});

test("a lock reaches the library", () => {
  expect(toLibrary({ ...line("one"), isLocked: true }, QUARTER).locked).toBe(true);
  expect(toLibrary(line("one"), QUARTER).locked).toBeFalsy();
});
