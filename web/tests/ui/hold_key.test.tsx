// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { HoldKey } from "../../src/ui/hold_key.tsx";
import { react, show, type Shown } from "./render.ts";

const onHeld = vi.fn<() => void>();
let page: Shown;
let key: HTMLElement;

beforeEach(() => {
  vi.useFakeTimers();
  onHeld.mockClear();
  page = show(<HoldKey text="Hold to use the real account" onHeld={onHeld} />);
  key = page.get("button");
});

afterEach(() => {
  page.remove();
  vi.useRealTimers();
});

const pointer = (type: string, button = 0): void =>
  react(() => void key.dispatchEvent(new PointerEvent(type, { button, bubbles: true })));
const space = (type: "keydown" | "keyup", isRepeated = false): boolean => {
  const event = new KeyboardEvent(type, { key: " ", repeat: isRepeated, bubbles: true, cancelable: true });
  react(() => void key.dispatchEvent(event));
  return event.defaultPrevented;
};
const pass = (ms: number): void => react(() => void vi.advanceTimersByTime(ms));

test("held for a second it acts once, and shows on the way that it is held", () => {
  pointer("pointerdown");
  expect(key.dataset["held"]).toBe("true");
  pass(999);
  expect(onHeld).not.toHaveBeenCalled();

  pass(1);
  expect(onHeld).toHaveBeenCalledTimes(1);
  expect(key.dataset["held"]).toBe("false");

  pass(5000);
  expect(onHeld).toHaveBeenCalledTimes(1);
});

test.each(["pointerup", "pointerleave", "pointercancel", "blur"])("%s ends it", (end) => {
  pointer("pointerdown");
  pass(900);

  pointer(end);
  pass(5000);

  expect(onHeld).not.toHaveBeenCalled();
  expect(key.dataset["held"]).toBe("false");
});

test("half a second twice is not a second", () => {
  for (let count = 0; count < 2; count += 1) {
    pointer("pointerdown");
    pass(600);
    pointer("pointerup");
  }
  pass(5000);

  expect(onHeld).not.toHaveBeenCalled();
});

test("the menu that a long press opens on a touch screen does not come between", () => {
  const menu = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });
  pointer("pointerdown");
  pass(500);

  react(() => void key.dispatchEvent(menu));
  pass(500);

  expect(menu.defaultPrevented).toBe(true);
  expect(onHeld).toHaveBeenCalledTimes(1);
});

test("a finger that slides off counts as leaving: the text it touched does not keep the pointer", () => {
  const text = page.get("button > span");
  const release = vi.fn<(id: number) => void>();
  Object.assign(text, { hasPointerCapture: () => true, releasePointerCapture: release });

  react(() => void text.dispatchEvent(new PointerEvent("pointerdown", { pointerId: 7, bubbles: true })));

  expect(release).toHaveBeenCalledWith(7);
});

test("only the first button of the mouse counts", () => {
  pointer("pointerdown", 2);
  pass(5000);

  expect(onHeld).not.toHaveBeenCalled();
});

test("the space bar holds it as well; its repetitions do not start again", () => {
  expect(space("keydown")).toBe(true);
  pass(600);
  space("keydown", true);
  pass(400);

  expect(onHeld).toHaveBeenCalledTimes(1);
});

test("letting the space bar go ends it", () => {
  space("keydown");
  pass(900);
  space("keyup");
  pass(5000);

  expect(onHeld).not.toHaveBeenCalled();
});

test("a click alone does nothing", () => {
  react(() => key.click());
  pass(5000);

  expect(onHeld).not.toHaveBeenCalled();
});

test("a key that is taken away while it is held never acts", () => {
  pointer("pointerdown");
  pass(500);

  page.remove();
  vi.advanceTimersByTime(5000);

  expect(onHeld).not.toHaveBeenCalled();
});
