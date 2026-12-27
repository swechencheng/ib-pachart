// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TextField } from "../../src/draw/text_field.tsx";
import { react, show, type Shown } from "../ui/render.ts";
import { type Desk, openDesk } from "./bars.ts";
import { click } from "./pointer.ts";
import { at, drawingOf } from "./samples.ts";

const NOTE = drawingOf("text", [at(5, 27_640)], { id: "note", text: "old" });

let desk: Desk;
let page: Shown;

beforeEach(() => {
  vi.useFakeTimers();
  desk = openDesk();
  page = show(<TextField {...desk} />);
});

afterEach(() => {
  page.remove();
  desk.layer.dispose();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const field = (): HTMLTextAreaElement => page.get<HTMLTextAreaElement>("textarea");
const isOpen = (): boolean => page.all("textarea").length > 0;
const words = (): readonly string[] => desk.book.drawings.value.map(({ text }) => text);
const type = (text: string): void => {
  field().value = text;
};
const pressKey = (key: string, more: KeyboardEventInit = {}): boolean => {
  let isFree = true;
  react(() => {
    isFree = field().dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...more }));
  });
  return isFree;
};
/** Place a new text with the mouse. */
const place = (): void =>
  react(() => {
    desk.layer.arm("text");
    click(desk.chart, desk.x(5), desk.y(27_640));
  });
const open = (): void =>
  react(() => {
    desk.book.open([NOTE]);
    desk.layer.startWriting("note");
  });
/** The trader is long past the click that opened the field. */
const settle = (): void => void vi.advanceTimersByTime(1000);

test("a new text gets a field at its place, ready to be written", () => {
  expect(isOpen()).toBe(false);

  place();

  expect(document.activeElement).toBe(field());
  expect(field().value).toBe("");
  expect(field().getAttribute("aria-label")).toBe("Text on the chart");
  expect(field().style.getPropertyValue("--x")).toBe(`${desk.x(5)}px`);
  expect(field().style.getPropertyValue("--y")).toBe(`${desk.y(27_640)}px`);
});

test("enter ends the text, with shift it makes a new line", () => {
  place();
  type("wedge");
  expect(pressKey("Enter", { shiftKey: true })).toBe(true);
  expect(isOpen()).toBe(true);

  type("wedge\ntop");
  expect(pressKey("Enter")).toBe(false);

  expect(isOpen()).toBe(false);
  expect(words()).toEqual(["wedge\ntop"]);
});

test("escape turns back to the old words", () => {
  open();
  expect(field().value).toBe("old");
  type("new");

  pressKey("Escape");

  expect(isOpen()).toBe(false);
  expect(words()).toEqual(["old"]);
});

test("keys that belong to the input of Chinese characters do not end the text", () => {
  place();
  type("\u6954");

  pressKey("Enter", { isComposing: true });
  pressKey("Enter", { keyCode: 229 });
  pressKey("Escape", { isComposing: true });

  expect(isOpen()).toBe(true);
});

test("a press elsewhere ends it before anybody else learns of the press", () => {
  open();
  settle();
  type("new");
  let seen: readonly string[] = [];
  desk.chart.root.addEventListener("pointerdown", () => {
    seen = words();
  });

  react(() => click(desk.chart, 700, 390));

  expect(seen).toEqual(["new"]);
  expect(isOpen()).toBe(false);
});

test("a press into the field itself does not end it", () => {
  open();

  react(() => void field().dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })));

  expect(isOpen()).toBe(true);
});

test("the click that has opened the field cannot take the focus away again", () => {
  place();

  field().blur();
  vi.advanceTimersByTime(0);

  expect(isOpen()).toBe(true);
  expect(document.activeElement).toBe(field());
});

test("later the text ends when something else gets the focus", () => {
  open();
  settle();
  type("new");

  react(() => field().blur());

  expect(isOpen()).toBe(false);
  expect(words()).toEqual(["new"]);
});

test("a look into another window leaves the field open", () => {
  open();
  settle();
  vi.spyOn(document, "hasFocus").mockReturnValue(false);

  react(() => field().blur());

  expect(isOpen()).toBe(true);
});

test("the field moves with the chart", () => {
  open();

  desk.chart.scrollPrices(30);
  desk.chart.repaint();

  expect(field().style.getPropertyValue("--y")).toBe(`${desk.y(27_640)}px`);
});

test("the field goes along with a roll, and the words stay in it", () => {
  place();
  type("wedge");

  react(() => desk.book.shift(16));
  desk.chart.repaint();

  expect(field().style.getPropertyValue("--y")).toBe(`${desk.y(27_656)}px`);
  expect(document.activeElement).toBe(field());
  pressKey("Enter");
  expect(isOpen()).toBe(false);
  expect(desk.book.drawings.value).toMatchObject([{ text: "wedge", points: [at(5, 27_656)] }]);
});

test("what is typed is kept when the field has to go", () => {
  open();
  type("new");

  page.remove();

  expect(words()).toEqual(["new"]);
});

test("a refresh keeps what is typed, before the page sends its drawings", () => {
  let sent: readonly string[] = [];
  window.addEventListener("pagehide", () => void (sent = words()), { once: true });
  open();
  type("new");

  react(() => void window.dispatchEvent(new Event("pagehide")));

  expect(sent).toEqual(["new"]);
});

test("a double click on another text ends the first one with its own words", () => {
  const other = drawingOf("text", [at(20, 27_600)], { id: "other", text: "second" });
  react(() => {
    desk.book.open([NOTE, other]);
    desk.layer.startWriting("note");
  });
  type("first");

  react(() => {
    desk.layer.endWriting("first");
    desk.layer.startWriting("other");
  });

  expect(field().value).toBe("second");
  expect(desk.layer.writing.value?.id).toBe("other");
  expect(words()).toEqual(["first", "second"]);
});
