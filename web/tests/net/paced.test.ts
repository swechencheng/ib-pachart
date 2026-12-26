import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { paced } from "../../src/net/paced.ts";

let runs: number[];
let start: number;

beforeEach(() => {
  vi.useFakeTimers();
  runs = [];
  start = Date.now();
});

afterEach(() => {
  vi.useRealTimers();
});

const write = (): void => void runs.push(Date.now() - start);

test("the first call acts at once, a single one is not repeated", () => {
  paced(150, write)();

  vi.advanceTimersByTime(1000);

  expect(runs).toEqual([0]);
});

test("many calls act at most once per pause, and the last one is never lost", () => {
  const call = paced(150, write);

  for (let count = 0; count < 40; count += 1) {
    call();
    vi.advanceTimersByTime(10);
  }
  vi.advanceTimersByTime(1000);

  expect(runs).toEqual([0, 150, 300, 450]);
});

test("after the pause a call acts at once again", () => {
  const call = paced(150, write);
  call();
  vi.advanceTimersByTime(200);

  call();

  expect(runs).toEqual([0, 200]);
});

test("cancelled means that nothing more comes, until the next call", () => {
  const call = paced(150, write);
  call();
  call();

  call.cancel();
  vi.advanceTimersByTime(1000);
  expect(runs).toEqual([0]);

  call();
  expect(runs).toEqual([0, 1000]);
});
