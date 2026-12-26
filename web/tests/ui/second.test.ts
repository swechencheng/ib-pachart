// @vitest-environment happy-dom
import { effect } from "@preact/signals";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { connectServer } from "../../src/net/api.ts";
import { hello } from "../../src/state.ts";
import { serverSecond } from "../../src/ui/second.ts";
import { openPage } from "../fake_page.ts";
import { setVisible } from "../net/fake_socket.ts";

/** The server's clock is 400 ms ahead of the one of the device. */
const AHEAD = 400;
let ahead: number;
let seen: (readonly [number, number])[];

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(1_000_000);
  openPage();
  ahead = AHEAD;
  connectServer({ ...fakeApi(), nowMs: () => Date.now() + ahead });
  seen = [];
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

function fakeApi() {
  const nobody = (): Promise<never> => Promise.reject(new Error("no server"));
  return { watch: () => undefined, command: nobody, switchAccount: nobody, rollNow: nobody };
}

const watch = (): (() => void) => effect(() => void seen.push([serverSecond.value, Date.now()]));

test("the second changes in the moment it changes on the server", () => {
  const stop = watch();

  vi.advanceTimersByTime(2000);

  expect(seen).toEqual([
    [1000, 1_000_000],
    [1001, 1_000_600],
    [1002, 1_001_600],
  ]);
  stop();
});

test("nothing runs when nobody looks, and whoever looks again sees the present", () => {
  watch()();
  expect(vi.getTimerCount()).toBe(0);
  vi.advanceTimersByTime(60_000);

  const stop = watch();

  expect(seen.at(-1)).toEqual([1060, 1_060_000]);
  stop();
  expect(vi.getTimerCount()).toBe(0);
});

test("a hidden page rests and shows the present at once when it comes back", () => {
  const stop = watch();
  setVisible(false);
  vi.advanceTimersByTime(30_000);
  expect(seen.length).toBeLessThanOrEqual(2);
  expect(vi.getTimerCount()).toBe(0);

  setVisible(true);

  expect(seen.at(-1)).toEqual([1030, 1_030_000]);
  stop();
});

test("two who look share one timer", () => {
  const stops = [watch(), watch()];

  expect(vi.getTimerCount()).toBe(1);
  for (const stop of stops) stop();
});

test("the greeting of the server sets the clock, and the right second is there at once", () => {
  const stop = watch();

  ahead = 3_600_100;
  if (hello.value !== null) hello.value = { ...hello.value };
  vi.advanceTimersByTime(1000);

  expect(seen).toEqual([
    [1000, 1_000_000],
    [4600, 1_000_000],
    [4601, 1_000_900],
  ]);
  expect(vi.getTimerCount()).toBe(1);
  stop();
});
