// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { LookBar } from "../../src/draw/look_bar.tsx";
import { lookFor } from "../../src/draw/looks.ts";
import { react, show, type Shown } from "../ui/render.ts";
import { type Desk, openDesk } from "./bars.ts";
import { PANE } from "./fake_chart.ts";
import { drag, hover, lift, press } from "./pointer.ts";
import { at, drawingOf, line, PLAIN } from "./samples.ts";

const SIZE = { width: 340, height: 32 };

let desk: Desk;
let page: Shown;

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(SIZE.width);
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(SIZE.height);
  desk = openDesk();
  page = show(<LookBar {...desk} />);
});

afterEach(() => {
  page.remove();
  desk.layer.dispose();
  localStorage.clear();
  vi.restoreAllMocks();
});

const NOTE = drawingOf("text", [at(5, 27_640)], { id: "note", text: "old" });
const isShown = (): boolean => page.all(".look-bar").length > 0;
const namesOf = (selector: string): readonly (string | null)[] =>
  page.all(selector).map((button) => button.getAttribute("aria-label"));
const names = (): readonly (string | null)[] => namesOf("button");
const pressed = (): readonly (string | null)[] => namesOf('button[aria-pressed="true"]');
const pressKey = (name: string): void =>
  react(() => page.get<HTMLButtonElement>(`button[aria-label="${name}"]`).click());
const placeOf = (name: "--x" | "--y"): number => Number.parseFloat(page.get(".look-bar").style.getPropertyValue(name));

/** Open these drawings and select them. */
const select = (...drawings: readonly ReturnType<typeof line>[]): void =>
  react(() => {
    desk.book.open(drawings);
    desk.layer.select(drawings.map(({ id }) => id));
  });

test("the bar is there while something is selected", () => {
  react(() => desk.book.open([line("one")]));
  expect(isShown()).toBe(false);

  react(() => desk.layer.select(["one"]));
  expect(isShown()).toBe(true);

  react(() => desk.layer.select([]));
  expect(isShown()).toBe(false);
});

test("it makes room while the drawing follows the pointer", () => {
  select(line("one"));

  react(() => press(desk.chart, desk.x(6), desk.y(27_650)));
  expect(isShown()).toBe(true);
  react(() => drag(desk.chart, desk.x(7), desk.y(27_660)));
  expect(isShown()).toBe(false);

  react(() => lift(desk.chart, desk.x(7), desk.y(27_660)));
  expect(isShown()).toBe(true);
});

test("its keys tell the look of the drawing", () => {
  select({ ...line("one"), look: { color: "lime", width: 2, isDashed: true }, isLocked: true });

  expect(pressed()).toEqual(["Lime", "Medium line", "Dashed line", "Lock"]);
});

test("a choice changes the drawing, is one step and counts for the next one of its kind", () => {
  select(line("one"));

  pressKey("Orchid");
  pressKey("Thick line");
  pressKey("Dashed line");

  const look = { color: "orchid", width: 3, isDashed: true };
  expect(desk.book.drawings.value[0]?.look).toEqual(look);
  expect(lookFor("trend-line")).toEqual(look);
  desk.book.undo();
  expect(desk.book.drawings.value[0]?.look).toEqual({ ...look, isDashed: false });
});

test("of several drawings only what they have in common is pressed", () => {
  const pink = { ...line("one"), look: { ...PLAIN, color: "pink" as const } };
  select(pink, line("two"));
  expect(pressed()).toEqual(["Thin line"]);

  pressKey("Pink");

  expect(pressed()).toEqual(["Pink", "Thin line"]);
});

test("a text has no line but can be written", () => {
  select(NOTE);
  expect(names()).not.toEqual(expect.arrayContaining(["Thin line"]));
  expect(names()).not.toContain("Dashed line");

  pressKey("Change the text");

  expect(desk.layer.writing.value).toEqual(NOTE);
  expect(isShown()).toBe(false);
});

test("a locked text can be unlocked but not written", () => {
  select({ ...NOTE, isLocked: true });
  expect(names()).not.toContain("Change the text");

  pressKey("Lock");

  expect(names()).toContain("Change the text");
});

test("a drawing can be copied and deleted there", () => {
  select(line("one"));

  pressKey("Copy");
  expect(desk.book.drawings.value).toHaveLength(2);
  expect(isShown()).toBe(true);

  pressKey("Delete");
  expect(desk.book.drawings.value).toEqual([line("one")]);
  expect(isShown()).toBe(false);
});

test("it stands above the drawing and moves with the chart", () => {
  select(line("one", 27_600));
  const [x, y] = [placeOf("--x"), placeOf("--y")];
  expect(x + SIZE.width / 2).toBe(desk.x(6));
  expect(y + SIZE.height).toBeLessThan(desk.y(27_620));

  desk.chart.scrollPrices(20);
  desk.chart.repaint();

  expect([placeOf("--x"), placeOf("--y")]).toEqual([x, y + 20]);
});

test("it does not run away from the pointer that is on it", () => {
  select(line("one", 27_600));
  const y = placeOf("--y");
  const point = (type: string): void => void page.get(".look-bar").dispatchEvent(new PointerEvent(type));

  point("pointerenter");
  desk.chart.scrollPrices(20);
  desk.chart.repaint();
  expect(placeOf("--y")).toBe(y);

  point("pointerleave");
  expect(placeOf("--y")).toBe(y + 20);
});

test("it never covers the chips of the orders at the right edge", () => {
  const level = drawingOf("horizontal-line", [at(3, 27_640)], { id: "level" });
  const pressAtEdge = (): void =>
    react(() => {
      press(desk.chart, PANE.width - 10, desk.y(27_640));
      lift(desk.chart, PANE.width - 10, desk.y(27_640));
    });
  const chipFrom = (left: number, isHidden = false): void => {
    const chip = Object.assign(document.createElement("div"), { className: "order-chip", hidden: isHidden });
    Object.defineProperty(chip, "offsetLeft", { value: left });
    desk.chart.root.append(chip);
  };
  react(() => desk.book.open([level]));
  pressAtEdge();
  expect(placeOf("--x") + SIZE.width).toBe(PANE.width - 4);

  chipFrom(680);
  chipFrom(590);
  chipFrom(0, true); // its line is of another contract, so it has no place
  desk.chart.repaint();

  expect(placeOf("--x") + SIZE.width).toBe(590 - 4);
});

test("at a line across the chart it stands where the trader has pressed", () => {
  react(() => desk.book.open([drawingOf("horizontal-line", [at(3, 27_640)], { id: "level" })]));

  for (const x of [300, 500]) {
    react(() => {
      hover(desk.chart, x, desk.y(27_640));
      press(desk.chart, x, desk.y(27_640));
      lift(desk.chart, x, desk.y(27_640));
    });
    expect(placeOf("--x") + SIZE.width / 2).toBe(x);
  }
});
