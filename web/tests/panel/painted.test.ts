// @vitest-environment happy-dom
import { effect } from "@preact/signals";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { live } from "../../src/data/live.ts";
import { painted, paintWithFrames, shownOnPanel } from "../../src/panel/painted.ts";
import { chosenQuantity } from "../../src/settings.ts";
import { ask, bid, lastPrice, market, pad, trade } from "../../src/state.ts";
import { CONTRACT, EMPTY_TRADE, MES, openPage, positionOf, SIGNAL_BAR } from "../fake_page.ts";
import { BARS } from "./stage.ts";

let stop = (): void => {};

beforeEach(() => {
  vi.useFakeTimers();
  openPage();
  live.store.reset(BARS, false);
  stop = paintWithFrames();
  vi.advanceTimersToNextFrame();
});

afterEach(() => {
  stop();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

test("what arrives between two frames is not painted before the next one", () => {
  lastPrice.value = 27650;
  expect(painted.lastPrice.value).toBe(27640);

  vi.advanceTimersToNextFrame();

  expect(painted.lastPrice.value).toBe(27650);
});

test("all values change in one step, so that nobody sees a new price beside an old position", () => {
  const seen: unknown[] = [];
  const stopWatching = effect(() => {
    seen.push([painted.bid.value, painted.ask.value, painted.position.value?.quantity ?? 0]);
  });

  bid.value = 27650;
  ask.value = 27651;
  trade.value = { ...EMPTY_TRADE, positions: [positionOf(2)] };
  vi.advanceTimersToNextFrame();
  stopWatching();

  expect(seen).toEqual([
    [27640, 27641, 0],
    [27650, 27651, 2],
  ]);
});

test("many changes ask for one frame, and without a change there is none", () => {
  const asked = vi.spyOn(globalThis, "requestAnimationFrame");

  for (let price = 27641; price < 27660; price += 1) lastPrice.value = price;
  expect(asked).toHaveBeenCalledTimes(1);

  vi.advanceTimersToNextFrame();
  vi.advanceTimersByTime(1000);
  expect(asked).toHaveBeenCalledTimes(1);
});

test("at the beginning everything is there without waiting for a frame", () => {
  stop();
  lastPrice.value = 27700;

  stop = paintWithFrames();

  expect(painted.lastPrice.value).toBe(27700);
});

test("when the panel is gone no frame is asked for any more", () => {
  lastPrice.value = 27700;
  stop();
  const asked = vi.spyOn(globalThis, "requestAnimationFrame");

  vi.advanceTimersByTime(100);
  lastPrice.value = 27701;

  expect(asked).not.toHaveBeenCalled();
  expect(painted.lastPrice.value).toBe(27640);
});

test("an entry is made of what is painted, whatever has arrived since", () => {
  const before = shownOnPanel();

  chosenQuantity.value = 3;
  pad.value = { now: { ...SIGNAL_BAR, time: 3300 }, close: null };
  trade.value = { ...EMPTY_TRADE, positions: [positionOf(1)] };
  market.value = null;

  expect(shownOnPanel()).toEqual(before);
  expect(before).toEqual({
    market: { symbol: "MES", instrument: MES, contract: CONTRACT, roll: null },
    position: null,
    pad: { now: SIGNAL_BAR, close: { ...SIGNAL_BAR, time: 3300 } },
    quantity: 1,
    rule: EMPTY_TRADE.limits.rule,
    isReversing: false,
  });

  vi.advanceTimersToNextFrame();
  expect(shownOnPanel()).toMatchObject({ market: null, quantity: 3, position: null });
});

test("the two bars behind the keys, the running one with every price", () => {
  expect(painted.bars.value).toEqual({ final: BARS[0], running: BARS[1] });

  const running = { time: 3300, open: 27645, high: 27650, low: 27632, close: 27650 };
  live.store.put([running]);
  vi.advanceTimersToNextFrame();

  expect(painted.bars.value).toEqual({ final: BARS[0], running });
});

test("before the first trade of a bar there is no running one, and without prices there is none at all", () => {
  pad.value = { now: SIGNAL_BAR, close: null };
  vi.advanceTimersToNextFrame();
  expect(painted.bars.value).toEqual({ final: BARS[0], running: null });

  pad.value = null;
  vi.advanceTimersToNextFrame();
  expect(painted.bars.value).toEqual({ final: null, running: null });
});

test("a bar the page does not have yet is left out", () => {
  pad.value = { now: { ...SIGNAL_BAR, time: 3600 }, close: { ...SIGNAL_BAR, time: 2990 } };

  vi.advanceTimersToNextFrame();

  expect(painted.bars.value).toEqual({ final: null, running: null });
});
