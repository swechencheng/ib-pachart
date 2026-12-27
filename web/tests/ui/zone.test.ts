// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { followZone } from "../../src/ui/zone.ts";
import { setVisible } from "../net/fake_socket.ts";

const reload = vi.fn();
let stop: () => void;

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubEnv("TZ", "Europe/Stockholm");
  reload.mockClear();
  stop = followZone(reload);
});

afterEach(() => {
  stop();
  setVisible(true);
  vi.unstubAllEnvs();
  vi.useRealTimers();
});

test("in the same time zone the page stays as it is", () => {
  vi.advanceTimersByTime(3_600_000);
  setVisible(true);

  expect(reload).not.toHaveBeenCalled();
});

test("on a journey the page is loaded again, or its axis would have the hours of two zones", () => {
  vi.stubEnv("TZ", "America/New_York");
  vi.advanceTimersByTime(10_000);

  expect(reload).toHaveBeenCalledOnce();
});

test("a computer that wakes up somewhere else does not wait for the timer", () => {
  setVisible(false);
  vi.stubEnv("TZ", "Asia/Tokyo");

  setVisible(true);

  expect(reload).toHaveBeenCalledOnce();
});

test("nothing is watched any more after the end", () => {
  stop();
  vi.stubEnv("TZ", "America/New_York");
  vi.advanceTimersByTime(60_000);
  setVisible(true);

  expect(reload).not.toHaveBeenCalled();
});
