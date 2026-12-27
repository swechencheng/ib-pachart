// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { coverPlace, isAimed, isRecent } from "../../src/ui/aim.ts";

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.runAllTimers();
  vi.useRealTimers();
});

const covers = (): readonly HTMLElement[] => [...document.querySelectorAll<HTMLElement>(".cover")];
const press = new MouseEvent("click", { detail: 1 });
const byKeyboard = new MouseEvent("click", { detail: 0 });

test("a press is meant for what has been there for a moment", () => {
  const since = performance.now();

  vi.advanceTimersByTime(399);
  expect(isAimed(press, since)).toBe(false);

  vi.advanceTimersByTime(1);
  expect(isAimed(press, since)).toBe(true);
});

test("what has changed is recent for as long as the second press of a double click may take", () => {
  const change = performance.now();

  vi.advanceTimersByTime(399);
  expect(isRecent(change)).toBe(true);

  vi.advanceTimersByTime(1);
  expect(isRecent(change)).toBe(false);
});

test("the keyboard presses what has the focus, however new it is", () => {
  expect(isAimed(byKeyboard, performance.now())).toBe(true);
});

test("a place that has become free takes the presses for a moment", () => {
  coverPlace(new DOMRect(900, 600, 300, 80));

  const [cover] = covers();
  const place = ["left", "top", "width", "height"].map((side) => cover?.style.getPropertyValue(`--${side}`));
  expect(place).toEqual(["900px", "600px", "300px", "80px"]);
  vi.advanceTimersByTime(399);
  expect(covers()).toHaveLength(1);
  vi.advanceTimersByTime(1);
  expect(covers()).toHaveLength(0);
});
