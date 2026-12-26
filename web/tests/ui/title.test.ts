// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { connection, lastPrice, market, trade } from "../../src/state.ts";
import { followTitle } from "../../src/ui/title.ts";
import { EMPTY_TRADE, openPage } from "../fake_page.ts";

let stop: () => void;

beforeEach(() => {
  vi.useFakeTimers();
  openPage();
  document.title = "pachart";
  stop = followTitle();
});

afterEach(() => {
  stop();
  vi.useRealTimers();
});

test("price and symbol, so that a glance at the tabs is enough", () => {
  expect(document.title).toBe("6910.00 MES");
});

test("it changes at most once a second and ends with the newest price", () => {
  const seen = new Set<string>();

  for (let count = 1; count <= 40; count += 1) {
    lastPrice.value = 27_640 + count;
    vi.advanceTimersByTime(50);
    seen.add(document.title);
  }
  vi.advanceTimersByTime(1000);

  expect(seen.size).toBeLessThanOrEqual(3);
  expect(document.title).toBe("6920.00 MES");
});

test("real money is called by its name at once", () => {
  trade.value = { ...EMPTY_TRADE, account: "real" };
  vi.advanceTimersByTime(1000);

  expect(document.title).toBe("REAL 6910.00 MES");
});

test("an old price does not pose as a live one", () => {
  connection.value = "lost";
  vi.advanceTimersByTime(5000);
  expect(document.title).toBe("MES, no live data");

  connection.value = "live";
  vi.advanceTimersByTime(1000);
  expect(document.title).toBe("6910.00 MES");
});

test("before there is a chart the page has its own name", () => {
  market.value = null;
  vi.advanceTimersByTime(1000);

  expect(document.title).toBe("pachart");
});

test("stopped, it stays as it is", () => {
  stop();

  lastPrice.value = 27_700;
  vi.advanceTimersByTime(5000);

  expect(document.title).toBe("6910.00 MES");
});
