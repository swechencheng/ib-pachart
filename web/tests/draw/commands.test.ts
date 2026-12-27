// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test } from "vitest";
import { type Book, createBook } from "../../src/draw/book.ts";
import { type Commands, createCommands } from "../../src/draw/commands.ts";
import type { Drawing } from "../../src/draw/drawing.ts";
import { createLayer, type DrawingLayer } from "../../src/draw/layer.ts";
import { lookFor, rememberLook } from "../../src/draw/looks.ts";
import { activeTool, toasts } from "../../src/state.ts";
import { barsFrom, createFakeChart, type FakeChart, TICK } from "./fake_chart.ts";
import { click, drag, press } from "./pointer.ts";
import { at, line, PLAIN, TEN } from "./samples.ts";

let chart: FakeChart;
let book: Book;
let layer: DrawingLayer;
let commands: Commands;

beforeEach(() => {
  chart = createFakeChart(barsFrom(TEN, 40));
  book = createBook();
  layer = createLayer(chart, book, {
    hours: () => "all",
    grid: { tickSize: TICK, decimals: 2 },
    report: (what, error) => {
      throw new Error(`${what}: ${String(error)}`);
    },
  });
  commands = createCommands(chart, layer, book);
  toasts.value = [];
});

afterEach(() => layer.dispose());

const drawings = (): readonly Drawing[] => book.drawings.value;
const ids = (): readonly string[] => drawings().map(({ id }) => id);
const locked = (id: string): Drawing => ({ ...line(id), isLocked: true });
const said = (): string => toasts.value.map(({ text }) => text).join(" ");

function open(...items: readonly Drawing[]): void {
  book.open(items);
  layer.select(items.map(({ id }) => id));
}

test("a second press on a tool puts it away", () => {
  commands.toggleTool("ray");
  expect(activeTool.value).toBe("ray");

  commands.toggleTool("arrow");
  expect(activeTool.value).toBe("arrow");

  commands.toggleTool("arrow");
  expect(activeTool.value).toBeNull();
});

test("the selected drawings are removed in one step", () => {
  open(line("one"), line("two"), line("three"));
  layer.select(["one", "three"]);

  expect(commands.removeSelected()).toBe(true);
  expect(ids()).toEqual(["two"]);
  expect(layer.selection.value).toEqual([]);

  commands.undo();
  expect(ids()).toEqual(["one", "two", "three"]);
});

test("without a selection there is nothing to remove, and the key is free for others", () => {
  book.open([line("one")]);

  expect(commands.removeSelected()).toBe(false);
  expect(ids()).toEqual(["one"]);
});

test("a locked drawing stays and the page says why", () => {
  open(locked("one"), line("two"));

  expect(commands.removeSelected()).toBe(true);
  expect(ids()).toEqual(["one"]);
  expect(said()).toBe("");

  expect(commands.removeSelected()).toBe(true);
  expect(ids()).toEqual(["one"]);
  expect(said()).toMatch(/locked/i);
});

test("everything but the locked drawings can be removed at once and taken back", () => {
  book.open([line("one"), locked("two"), line("three")]);

  commands.removeAll();
  expect(ids()).toEqual(["two"]);
  expect(said()).toMatch(/2 drawings.*Z/);

  commands.undo();
  expect(ids()).toEqual(["one", "two", "three"]);
});

test("when only locked drawings are left, the page says why they stay", () => {
  book.open([locked("one"), locked("two")]);

  commands.removeAll();

  expect(ids()).toEqual(["one", "two"]);
  expect(said()).toMatch(/locked/i);
});

test("removing everything from an empty chart is no step and no message", () => {
  commands.removeAll();

  expect(book.undo()).toBe(false);
  expect(said()).toBe("");
});

test("a copy lies a little lower to the right, on whole bars and ticks, and is selected", () => {
  open(locked("one"));

  commands.duplicateSelected();

  const [original, copy] = drawings();
  expect(original).toEqual(locked("one"));
  expect(copy).toMatchObject({ kind: "trend-line", isLocked: false, look: PLAIN });
  // A bar is 10 px wide and a tick 2 px high.
  expect(copy?.points).toEqual([at(2, 27_632), at(14, 27_652)]);
  expect(copy?.id).not.toBe("one");
  expect(layer.selection.value).toEqual([copy?.id]);
});

test("a new look goes to the selected drawings and to the next ones of their kind", () => {
  rememberLook("trend-line", PLAIN);
  open(line("one"), line("two"));
  layer.select(["two"]);

  commands.setLook({ color: "orchid" });
  commands.setLook({ width: 3 });

  expect(drawings().map(({ look }) => look)).toEqual([PLAIN, { color: "orchid", width: 3, isDashed: false }]);
  expect(lookFor("trend-line")).toEqual({ color: "orchid", width: 3, isDashed: false });
  expect(layer.selection.value).toEqual(["two"]);
});

test("the lock closes for all selected drawings and opens only when all are locked", () => {
  open(locked("one"), line("two"));

  commands.toggleLock();
  expect(drawings().map(({ isLocked }) => isLocked)).toEqual([true, true]);

  commands.toggleLock();
  expect(drawings().map(({ isLocked }) => isLocked)).toEqual([false, false]);
});

test("escape drops the unfinished line with its tool, then clears the selection, then is free for others", () => {
  open(line("one"));
  expect(commands.escape()).toBe(true);
  expect(layer.selection.value).toEqual([]);
  expect(commands.escape()).toBe(false);

  commands.toggleTool("trend-line");
  click(chart, 300, 100);
  expect(commands.escape()).toBe(true);
  expect(activeTool.value).toBeNull();
  expect(drawings()).toHaveLength(1);
});

test("escape and undo in the middle of a drag only bring the drawing back", () => {
  const middle = chart.chart.timeScale().logicalToCoordinate(6 as never) ?? 0;
  for (const stop of [() => void commands.escape(), commands.undo, commands.redo]) {
    open(line("one"));
    press(chart, middle, chart.yOf(27_650) ?? 0);
    drag(chart, middle + 30, 100);
    expect(chart.isFree()).toBe(false);

    stop();

    expect(chart.isFree()).toBe(true);
    expect(drawings()).toEqual([line("one")]);
    expect(layer.selection.value).toEqual(["one"]);
  }
});

test("what was taken back can be done again", () => {
  book.record([line("one")]);

  commands.undo();
  commands.redo();

  expect(ids()).toEqual(["one"]);
});
