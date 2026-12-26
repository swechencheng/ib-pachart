// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { lastHeardMs, lastPriceMs } from "../../src/net/line.ts";
import { connection, market, status } from "../../src/state.ts";
import { StaleVeil } from "../../src/ui/stale.tsx";
import { openPage } from "../fake_page.ts";
import { react, show, type Shown } from "./render.ts";

/** 14:32:10 on the clock of the trader, wherever the test runs. */
const LAST = new Date(2027, 0, 5, 14, 32, 10, 400).getTime();
let page: Shown;

beforeEach(() => {
  vi.useFakeTimers();
  openPage();
  prices(false);
  lastHeardMs.value = LAST;
  lastPriceMs.value = LAST;
  page = show(<StaleVeil />);
});

afterEach(() => {
  page.remove();
  vi.useRealTimers();
});

function prices(isStale: boolean, isOpen = true): void {
  const until = 2_000_000_000;
  status.value = { t: "status", feed: "ready", reason: "", markets: { MES: { isOpen, until, isStale } } };
}
const pass = (ms: number): void => react(() => void vi.advanceTimersByTime(ms));

test("nothing covers a chart that is live", () => {
  pass(60_000);

  expect(page.root.textContent).toBe("");
});

test("a connection that is gone for more than three seconds is told, with the last second that counts", () => {
  react(() => (connection.value = "lost"));
  pass(2999);
  expect(page.root.textContent).toBe("");

  pass(1);

  expect(page.text('.stale-veil[role="status"]')).toBe("No live data since 14:32:10");
});

test("connected again: gone at once, and the next loss counts from its own beginning", () => {
  react(() => (connection.value = "lost"));
  pass(4000);
  react(() => (connection.value = "live"));
  expect(page.root.textContent).toBe("");

  react(() => (connection.value = "lost"));
  pass(2000);

  expect(page.root.textContent).toBe("");
});

test("an open market without prices is told at once: the server has waited long enough", () => {
  lastPriceMs.value = LAST - 60_000;

  react(() => prices(true));

  expect(page.text(".stale-veil")).toBe("No live data since 14:31:10");
});

test("no prices are no news while the market is closed", () => {
  react(() => prices(true, false));

  expect(page.root.textContent).toBe("");
});

test("nobody knows when the last price came", () => {
  lastPriceMs.value = null;

  react(() => prices(true));

  expect(page.text(".stale-veil")).toBe("No live data");
});

test("without a chart there is nothing that could be old", () => {
  react(() => {
    market.value = null;
    connection.value = "opening";
  });
  pass(60_000);

  expect(page.root.textContent).toBe("");
});
