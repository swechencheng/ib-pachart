// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { type Book, createBook } from "../../src/draw/book.ts";
import type { Drawing } from "../../src/draw/drawing.ts";
import { createLayer, type DrawingLayer } from "../../src/draw/layer.ts";
import { activeTool, question } from "../../src/state.ts";
import { paintOf, wordsOn } from "./canvas.ts";
import { barsFrom, createFakeChart, type FakeChart, PANE, SPACING, TICK } from "./fake_chart.ts";
import { click, drag, hover, lift, press, touch } from "./pointer.ts";
import { at, drawingOf, line, TEN } from "./samples.ts";

const GRID = { tickSize: TICK, decimals: 2 };

let chart: FakeChart;
let book: Book;
let layer: DrawingLayer;

beforeEach(() => {
  chart = createFakeChart(barsFrom(TEN, 40));
  book = createBook();
  layer = createLayer(chart, book, { hours: () => "all", grid: GRID, report: fail });
});

afterEach(() => {
  layer.dispose();
  localStorage.clear();
  question.value = null;
  vi.restoreAllMocks();
});

function fail(what: string, error: unknown): void {
  throw new Error(`${what}: ${String(error)}`);
}

const x = (index: number): number => chart.chart.timeScale().logicalToCoordinate(index as never) ?? 0;
const y = (ticks: number): number => chart.yOf(ticks) ?? 0;
const drawings = (): readonly Drawing[] => book.drawings.value;

/** Take the line "one" of the book in its middle and move it one bar and ten ticks, without letting go. */
function startDrag(): void {
  book.open([line("one")]);
  layer.select(["one"]);
  press(chart, x(6), y(27_650));
  drag(chart, x(7), y(27_660));
}

test("what the trader draws comes into the book in one step", () => {
  layer.arm("trend-line");
  expect(activeTool.value).toBe("trend-line");

  click(chart, x(5), y(27_640) + 0.7);
  expect(drawings()).toEqual([]);
  click(chart, x(9), y(27_652) - 0.7);

  expect(drawings()).toMatchObject([{ kind: "trend-line", points: [at(5, 27_640), at(9, 27_652)] }]);
  expect(layer.selection.value).toEqual([drawings()[0]?.id]);
  expect(activeTool.value).toBeNull();
  expect(book.undo()).toBe(true);
  expect(drawings()).toEqual([]);
});

test.each([
  ["in the middle a fifth of what can be seen", 200, 40],
  ["near the lower edge only as far as there is room", 320, 28],
  ["near the upper edge too", 110, 31],
  ["and at the very edge still large enough to be taken", 390, 12],
])("a new position reaches to both sides: %s", (_where, height, ticks) => {
  layer.arm("long-position");

  click(chart, x(20), height);

  expect(drawings()).toMatchObject([{ kind: "long-position", exits: { stop: ticks, target: ticks } }]);
  expect(layer.selection.value).toHaveLength(1);
  book.undo();
  expect(drawings()).toEqual([]);
});

test("the copy of a position keeps its size, also when it leaves the pane", () => {
  const large = drawingOf("long-position", [at(5, 27_640), at(20, 27_640)], { id: "large", exits: { stop: 300, target: 300 } });
  book.open([large]);
  layer.select(["large"]);

  press(chart, x(12), y(27_640), { metaKey: true });
  drag(chart, x(15), y(27_640), { metaKey: true });
  lift(chart, x(15), y(27_640), { metaKey: true });

  expect(drawings().map(({ exits }) => exits)).toEqual([large.exits, large.exits]);
});

test("the book is shown, and what is taken back disappears from the chart", () => {
  expect(paintOf(chart)).toEqual([]);

  book.record([line("one")]);
  expect(paintOf(chart)).not.toEqual([]);

  book.undo();
  expect(paintOf(chart)).toEqual([]);
});

test("a drag is one step, with all prices on a tick again", () => {
  book.open([line("one")]);
  layer.select(["one"]);

  press(chart, x(6), y(27_650));
  drag(chart, x(7), y(27_650) - 10);
  drag(chart, x(7), y(27_650) - 20.7);
  lift(chart, x(7), y(27_650) - 20.7);

  expect(drawings()[0]?.points).toEqual([at(1, 27_650), at(13, 27_670)]);
  book.undo();
  expect(drawings()).toEqual([line("one")]);
});

test("a drag that ends on the old tick is no step, and the drawing goes back there", () => {
  book.open([line("one")]);
  layer.select(["one"]);
  const before = paintOf(chart);

  press(chart, x(6), y(27_650));
  drag(chart, x(6), y(27_650) + 5);
  drag(chart, x(6), y(27_650) + 0.6);
  lift(chart, x(6), y(27_650) + 0.6);

  expect(book.undo()).toBe(false);
  expect(paintOf(chart)).toEqual(before);
});

test("the selection stays through a drag and is cleared by a click beside the drawings", () => {
  startDrag();
  lift(chart, x(7), y(27_660));
  expect(layer.selection.value).toEqual(["one"]);

  click(chart, 700, 390);
  expect(layer.selection.value).toEqual([]);
});

test("a line that is not selected lets the chart scroll and keeps its place", () => {
  book.open([line("one")]);

  press(chart, x(6), y(27_650));
  expect(chart.isFree()).toBe(true);
  drag(chart, x(9), y(27_660));
  lift(chart, x(9), y(27_660));

  expect(layer.selection.value).toEqual([]);
  expect(drawings()).toEqual([line("one")]);
});

test("a click selects a line, and then it follows the pointer", () => {
  book.open([line("one"), line("two", 27_600)]);
  layer.select(["two"]);

  click(chart, x(6), y(27_650));
  expect(layer.selection.value).toEqual(["one"]);

  press(chart, x(6), y(27_650));
  drag(chart, x(7), y(27_660));
  lift(chart, x(7), y(27_660));
  expect(drawings()[0]?.points[0]).toEqual(at(1, 27_650));
});

test("the end of a line follows the pointer at once", () => {
  book.open([line("one")]);

  press(chart, x(12), y(27_660));
  drag(chart, x(14), y(27_680));
  lift(chart, x(14), y(27_680));

  expect(drawings()[0]?.points).toEqual([at(0, 27_640), at(14, 27_680)]);
  expect(layer.selection.value).toEqual(["one"]);
});

test.each<readonly [string, (type: "down" | "move" | "up", at: number) => void]>([
  ["the mouse", (type, at) => void { down: press, move: drag, up: lift }[type](chart, x(at), y(27_650))],
  ["a finger", (type, at) => void touch(chart, type, x(at), y(27_650))],
])("a locked line lets the chart scroll also when it is selected, with %s", (_what, pointer) => {
  const locked = { ...line("one"), isLocked: true };
  book.open([locked]);
  layer.select(["one"]);

  pointer("down", 6);
  expect(chart.isFree()).toBe(true);
  pointer("move", 9);
  pointer("up", 9);

  expect(layer.selection.value).toEqual(["one"]);
  expect(drawings()).toEqual([locked]);
});

test("command and a click add a line to the selection, and take it out again, also a locked one", () => {
  book.open([line("one"), { ...line("two", 27_600), isLocked: true }]);
  layer.select(["one"]);

  click(chart, x(6), y(27_610), { metaKey: true });
  expect(layer.selection.value).toEqual(["one", "two"]);

  click(chart, x(6), y(27_610), { metaKey: true });
  expect(layer.selection.value).toEqual(["one"]);
});

const PLAN = drawingOf("long-position", [at(5, 27_640), at(20, 27_640)], { id: "plan", exits: { stop: 16, target: 32 } });

test("a click into the area of a drawing selects it, not only one on its lines", () => {
  book.open([PLAN, line("one")]);

  click(chart, x(16), y(27_660));

  expect(layer.selection.value).toEqual(["plan"]);
  expect(chart.isFree()).toBe(true);
});

test("a press into the area that moves is for the chart, also when it comes back", () => {
  book.open([PLAN]);

  press(chart, x(16), y(27_660));
  expect(chart.isFree()).toBe(true);
  drag(chart, x(10), y(27_660));
  drag(chart, x(16), y(27_660));
  lift(chart, x(16), y(27_660));

  expect(layer.selection.value).toEqual([]);
  expect(drawings()).toEqual([PLAN]);
});

test("a hand that trembles still clicks", () => {
  book.open([PLAN]);

  press(chart, x(16), y(27_660));
  drag(chart, x(16) + 2, y(27_660) - 1);
  lift(chart, x(16) + 2, y(27_660) - 1);

  expect(layer.selection.value).toEqual(["plan"]);
});

test("a click on an axis selects nothing, although a level ends right there", () => {
  book.open([drawingOf("horizontal-line", [at(3, 27_650)], { id: "level" })]);

  click(chart, PANE.width + 20, y(27_650));
  expect(layer.selection.value).toEqual([]);

  click(chart, PANE.width - 20, y(27_650));
  expect(layer.selection.value).toEqual(["level"]);
});

test("the right button selects no area", () => {
  book.open([PLAN]);

  press(chart, x(16), y(27_660), { button: 2 });
  lift(chart, x(16), y(27_660), { button: 2 });

  expect(layer.selection.value).toEqual([]);
});

test("a line that crosses the area comes first", () => {
  book.open([line("one"), PLAN]);

  click(chart, x(9), y(27_655));

  expect(layer.selection.value).toEqual(["one"]);
});

test("a click that places a drawing in the area does not select the one below", () => {
  book.open([PLAN]);
  layer.arm("horizontal-line");

  click(chart, x(16), y(27_660));

  expect(layer.selection.value).toEqual([drawings()[1]?.id]);
});

test("command and a click add an area to the selection, and take it out again", () => {
  book.open([PLAN, line("one", 27_600)]);
  layer.select(["one"]);

  click(chart, x(16), y(27_660), { metaKey: true });
  expect(layer.selection.value).toEqual(["one", "plan"]);

  click(chart, x(16), y(27_660), { metaKey: true });
  expect(layer.selection.value).toEqual(["one"]);
});

test("a drawing that is gone is not selected any more", () => {
  book.open([line("one"), line("two", 27_600)]);
  layer.select(["one", "two"]);

  book.record([line("two", 27_600)]);

  expect(layer.selection.value).toEqual(["two"]);
});

test("a hand does not stay behind when the drawing under the pointer is removed", () => {
  book.open([line("one")]);
  hover(chart, x(6), y(27_650));
  const hand = (): unknown => chart.primitives[0]?.hitTest?.(x(6), y(27_650));
  expect(hand()).toMatchObject({ cursorStyle: "pointer" });

  book.record([]);

  expect(hand()).toBeNull();
});

test("arming a tool clears the selection, and the same call with null puts it away", () => {
  book.open([line("one")]);
  layer.select(["one"]);

  layer.arm("ray");
  expect([activeTool.value, layer.selection.value]).toEqual(["ray", []]);

  layer.arm(null);
  expect(activeTool.value).toBeNull();
});

test("a drawing says when it follows the pointer, not for a mere click on it", () => {
  book.open([line("one")]);
  press(chart, x(6), y(27_650));
  expect(layer.isMoving.value).toBe(false);
  lift(chart, x(6), y(27_650));

  press(chart, x(6), y(27_650));
  drag(chart, x(7), y(27_660));
  expect(layer.isMoving.value).toBe(true);

  lift(chart, x(7), y(27_660));
  expect(layer.isMoving.value).toBe(false);
});

const INTERRUPTIONS: readonly (readonly [string, () => void])[] = [
  ["a dialog opens", () => void (question.value = { title: "", text: "", yes: "", isHeld: false, answer: () => undefined })],
  ["the window loses the focus", () => void window.dispatchEvent(new Event("blur"))],
  ["the right button is pressed", () => void document.body.dispatchEvent(new MouseEvent("mousedown", { button: 2, bubbles: true }))],
  ["a finger comes down", () => void touch(chart, "down", 300, 300, 2)],
  ["the browser takes the pointer", () => void window.dispatchEvent(new PointerEvent("pointercancel", { pointerId: 1 }))],
  ["the program calls it off", () => void layer.cancel()],
];

test.each(INTERRUPTIONS)("a drag ends without a trace when %s", (_when, interrupt) => {
  startDrag();
  expect(chart.isFree()).toBe(false);

  interrupt();
  drag(chart, x(12), y(27_700));
  lift(chart, x(12), y(27_700));

  expect([chart.isFree(), chart.isScaleHeld(), layer.isMoving.value]).toEqual([true, false, false]);
  expect(drawings()).toEqual([line("one")]);
  expect(book.undo()).toBe(false);
});

test("a field that loses the focus through the press does not end the drag", () => {
  const field = document.body.appendChild(document.createElement("input"));
  field.focus();
  startDrag();

  field.blur();
  drag(chart, x(8), y(27_670));
  lift(chart, x(8), y(27_670));

  expect(drawings()[0]?.points[0]).toEqual(at(2, 27_660));
  field.remove();
});

test("what comes from outside ends a drag and is shown", () => {
  startDrag();

  book.shift(8);
  drag(chart, x(12), y(27_700));

  expect(chart.isFree()).toBe(true);
  expect(drawings()).toEqual([line("one", 27_648)]);
});

test("a page that is put into the background ends a drag too", () => {
  startDrag();
  vi.spyOn(document, "hidden", "get").mockReturnValue(true);

  document.dispatchEvent(new Event("visibilitychange"));

  expect(chart.isFree()).toBe(true);
  expect(drawings()).toEqual([line("one")]);
});

test("a release that nobody saw ends the drag where the drawing is", () => {
  startDrag();

  hover(chart, x(20), y(27_700));

  expect(chart.isFree()).toBe(true);
  expect(drawings()[0]?.points[0]).toEqual(at(1, 27_650));
  expect(book.undo()).toBe(true);
});

test("the right button puts a tool away and shows no menu then", () => {
  layer.arm("trend-line");
  click(chart, x(5), y(27_640));
  const menu = (): boolean => chart.root.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));

  expect(menu()).toBe(false);
  expect(activeTool.value).toBeNull();
  expect(paintOf(chart)).toEqual([]);
  expect(menu()).toBe(true);
});

test("on a Mac a click with the control key is the right button and draws nothing", () => {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)");
  layer.arm("horizontal-line");

  press(chart, x(5), y(27_640), { ctrlKey: true });
  chart.root.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
  lift(chart, x(5), y(27_640), { ctrlKey: true });

  expect(drawings()).toEqual([]);
  expect(activeTool.value).toBeNull();
});

test("a finger that rests on the glass is no right button: it goes on placing the line, without a menu", () => {
  const rest = (): boolean =>
    chart.root.dispatchEvent(new PointerEvent("contextmenu", { pointerType: "touch", bubbles: true, cancelable: true }));
  layer.arm("trend-line");
  touch(chart, "down", 300, 200);
  touch(chart, "up", 300, 200);
  touch(chart, "down", 400, 100);

  expect(rest()).toBe(false);
  touch(chart, "move", 500, 100);
  touch(chart, "up", 500, 100);

  expect(drawings()).toHaveLength(1);
});

test("a second finger drops a half placed line and leaves the tool in the hand", () => {
  layer.arm("trend-line");
  touch(chart, "down", 300, 200);
  touch(chart, "up", 300, 200);
  touch(chart, "down", 400, 100);

  touch(chart, "down", 500, 300, 2);
  touch(chart, "up", 400, 100);
  touch(chart, "up", 500, 300, 2);

  expect(chart.isFree()).toBe(true);
  expect(drawings()).toEqual([]);
  expect(activeTool.value).toBe("trend-line");
});

test("a finger places a line: the first point where it comes down, the second where it lifts", () => {
  layer.arm("trend-line");
  touch(chart, "down", x(5), y(27_640));
  touch(chart, "up", x(5), y(27_640));
  touch(chart, "down", x(8), y(27_600));
  touch(chart, "move", x(9), y(27_652));
  touch(chart, "up", x(9), y(27_652));

  expect(drawings()[0]?.points).toEqual([at(5, 27_640), at(9, 27_652)]);
  expect(chart.isFree()).toBe(true);
});

test("a new text is written before it comes into the book", () => {
  layer.arm("text");
  click(chart, x(5), y(27_640));
  expect(layer.writing.value).toMatchObject({ kind: "text", text: "", points: [at(5, 27_640)] });
  expect(drawings()).toEqual([]);

  layer.endWriting("wedge top");

  expect(layer.writing.value).toBeNull();
  expect(drawings()).toMatchObject([{ kind: "text", text: "wedge top" }]);
  book.undo();
  expect(drawings()).toEqual([]);
});

test.each([["  \n"], [null]])("a new text that ends with %j leaves nothing behind", (words) => {
  layer.arm("text");
  click(chart, x(5), y(27_640));

  layer.endWriting(words);

  expect(drawings()).toEqual([]);
  expect(book.undo()).toBe(false);
  expect(paintOf(chart)).toEqual([]);
});

const NOTE = drawingOf("text", [at(5, 27_640)], { id: "note", text: "old" });
const twice = (px: number, py: number): boolean =>
  chart.chart.chartElement().dispatchEvent(new MouseEvent("dblclick", { clientX: px, clientY: py, bubbles: true }));

test("a double click on a text opens it, and its painted words make room", () => {
  book.open([NOTE]);
  twice(x(5) + 5, y(27_640) + 5);
  expect(layer.writing.value).toEqual(NOTE);
  expect(wordsOn(chart)).toEqual([]);

  layer.endWriting("new\nlines");

  expect(drawings()).toEqual([{ ...NOTE, text: "new\nlines" }]);
});

test("turning back leaves the old text, clearing it removes the drawing", () => {
  book.open([NOTE]);
  twice(x(5) + 5, y(27_640) + 5);
  layer.endWriting(null);
  expect(drawings()).toEqual([NOTE]);
  expect(wordsOn(chart)).toEqual(["old"]);

  twice(x(5) + 5, y(27_640) + 5);
  layer.endWriting("");
  expect(drawings()).toEqual([]);
});

test("a locked text is not opened", () => {
  book.open([{ ...NOTE, isLocked: true }]);

  twice(x(5) + 5, y(27_640) + 5);
  layer.startWriting("note");

  expect(layer.writing.value).toBeNull();
});

test("a text can be opened without a double click, and nothing else can", () => {
  book.open([NOTE, line("one")]);

  layer.startWriting("one");
  layer.startWriting("unknown");
  expect(layer.writing.value).toBeNull();

  layer.startWriting("note");
  expect(layer.writing.value).toEqual(NOTE);
});

test("a change from outside does not end the writing", () => {
  book.open([NOTE]);
  twice(x(5) + 5, y(27_640) + 5);

  book.record([...drawings(), line("one")]);
  layer.endWriting("new");

  expect(drawings().map(({ text }) => text)).toEqual(["new", ""]);
});

test("a new text that is being written moves with a roll, although it is not in the book yet", () => {
  layer.arm("text");
  click(chart, x(5), y(27_640));

  book.shift(200);

  expect(layer.writing.value).toMatchObject({ points: [at(5, 27_840)] });
  layer.endWriting("wedge");
  expect(drawings()).toMatchObject([{ text: "wedge", points: [at(5, 27_840)] }]);
});

test("a text that is being written moves with a roll", () => {
  book.open([NOTE]);
  layer.startWriting("note");

  book.shift(200);
  layer.endWriting("new");

  expect(drawings()).toEqual([{ ...NOTE, text: "new", points: [at(5, 27_840)] }]);
});

test("escape does not bring back a text that another page has deleted meanwhile", () => {
  book.open([NOTE]);
  layer.startWriting("note");

  book.open([]);
  layer.endWriting(null);

  expect(drawings()).toEqual([]);
  expect(paintOf(chart)).toEqual([]);
});

test("others can ask what is painted of some drawings, to keep clear of them", () => {
  book.open([line("one"), line("two", 27_600)]);

  const strokes = layer.paintedOf(["two"]).filter((item) => item.t === "line");

  expect(strokes).toMatchObject([{ a: { x: x(0), y: y(27_600) }, b: { x: x(12), y: y(27_620) } }]);
  expect(layer.paintedOf(["unknown"])).toEqual([]);
});

test("command and a drag leave a copy", () => {
  book.open([line("one")]);
  layer.select(["one"]);

  press(chart, x(6), y(27_650), { metaKey: true });
  drag(chart, x(6) + 3 * SPACING, y(27_650), { metaKey: true });
  lift(chart, x(6) + 3 * SPACING, y(27_650), { metaKey: true });

  expect(drawings().map(({ points }) => points[0])).toEqual(expect.arrayContaining([at(0, 27_640), at(3, 27_640)]));
  book.undo();
  expect(drawings()).toEqual([line("one")]);
});

test("afterwards the chart is free, no tool is active and the book lives on", () => {
  layer.arm("ray");
  layer.arm(null);
  startDrag();

  layer.dispose();

  expect([chart.isFree(), chart.isScaleHeld(), activeTool.value]).toEqual([true, false, null]);
  expect(chart.primitives).toEqual([]);
  book.record([]);
  expect(drawings()).toEqual([]);
});

test("words that are being written are kept when the layer goes", () => {
  layer.arm("text");
  click(chart, x(5), y(27_640));
  expect(layer.writing.value).not.toBeNull();

  layer.dispose();

  expect(layer.writing.value).toBeNull();
});
