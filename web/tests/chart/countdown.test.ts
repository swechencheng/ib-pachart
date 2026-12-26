// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { startCountdown } from "../../src/chart/countdown.ts";
import { connectServer } from "../../src/net/api.ts";
import { market, status } from "../../src/state.ts";
import { openPage } from "../fake_page.ts";
import { closeStage, openStage, type Stage } from "./stage.ts";

const BAR_MS = 300_000;
let stage: Stage;
let clock = 0;
let stop = (): void => {};
const shown: (number | null)[] = [];

/** The server's clock starts `ms` after the beginning of a bar and runs with the clock of the test. */
function start(ms: number): void {
  const offset = BAR_MS * 6_000_000 + ms - Date.now();
  clock = 0;
  const api = { nowMs: () => Date.now() + offset + clock };
  connectServer(api as unknown as Parameters<typeof connectServer>[0]);
  shown.length = 0;
  stop = startCountdown((left) => shown.push(left));
}
const openMarket = (isOpen: boolean): void => {
  status.value = { t: "status", feed: "ready", reason: "", markets: { MES: { isOpen, until: 0, isStale: false } } };
};

beforeEach(() => {
  stage = openStage();
  openPage();
  openMarket(true);
});
afterEach(() => {
  stop();
  closeStage();
});

test("the seconds change when those of the server do", () => {
  start(52_300);

  expect(shown).toEqual([248]);
  stage.frame(699);
  expect(shown).toEqual([248]);
  stage.frame(2);
  expect(shown.at(-1)).toBe(247);
  stage.frame(3000);
  expect(shown.at(-1)).toBe(244);
});

test("a new bar begins with five minutes", () => {
  start(299_500);

  expect(shown).toEqual([1]);
  stage.frame(500);
  expect(shown.at(-1)).toBe(300);
});

test("while the market is closed there is nothing to wait for", () => {
  openMarket(false);
  start(1000);
  expect(shown).toEqual([null]);
  stage.frame(5000);
  expect(shown).toEqual([null]);

  openMarket(true);
  expect(shown.at(-1)).toBe(294);

  openMarket(false);
  expect(shown.at(-1)).toBeNull();
});

test("without a symbol or a word about its market there is no countdown", () => {
  market.value = null;
  start(1000);
  expect(shown).toEqual([null]);

  stop();
  openPage();
  status.value = null;
  start(1000);
  expect(shown).toEqual([null]);
});

test("a correction of the clock is followed", () => {
  start(100_000);
  expect(shown).toEqual([200]);

  clock = 2500;
  stage.frame(1000);

  expect(shown.at(-1)).toBe(197);
});

test("a hidden page does not count and is right again at once when it is shown", () => {
  start(10_000);
  stage.hide(true);
  const before = shown.length;
  stage.frame(60_000);
  expect(shown).toHaveLength(before);
  expect(vi.getTimerCount()).toBe(0);

  stage.hide(false);

  expect(shown.at(-1)).toBe(230);
});

test("after the end nothing runs any more", () => {
  start(10_000);

  stop();
  stage.hide(false);
  openMarket(false);

  expect(shown).toEqual([290]);
  expect(vi.getTimerCount()).toBe(0);
});
