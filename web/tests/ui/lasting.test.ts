import { effect, signal } from "@preact/signals";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { lasting } from "../../src/ui/lasting.ts";

const MS = 1000;
const isOff = signal(false);
const isLong = lasting(() => isOff.value, MS);
let seen: boolean[] = [];

beforeEach(() => {
  vi.useFakeTimers();
  isOff.value = false;
  seen = [];
});

afterEach(() => vi.useRealTimers());

/** Until the result is called. */
const look = (): (() => void) => effect(() => void seen.push(isLong.value));

test("it is true only after the whole time, and false at once when it is over", () => {
  const stop = look();

  isOff.value = true;
  vi.advanceTimersByTime(MS - 1);
  expect(seen).toEqual([false]);
  vi.advanceTimersByTime(1);
  expect(seen).toEqual([false, true]);
  isOff.value = false;

  expect(seen).toEqual([false, true, false]);
  stop();
});

test("a break begins the time anew", () => {
  const stop = look();

  isOff.value = true;
  vi.advanceTimersByTime(MS - 1);
  isOff.value = false;
  isOff.value = true;
  vi.advanceTimersByTime(MS - 1);

  expect(seen).toEqual([false]);
  stop();
});

test("while nobody looks no timer runs, and who looks again does not see what was true long ago", () => {
  const stop = look();
  isOff.value = true;
  vi.advanceTimersByTime(MS);
  stop();
  expect(vi.getTimerCount()).toBe(0);
  isOff.value = false;
  isOff.value = true;
  seen = [];

  const stopAgain = look();

  expect(seen.at(-1)).toBe(false);
  vi.advanceTimersByTime(MS);
  expect(seen.at(-1)).toBe(true);
  stopAgain();
});
