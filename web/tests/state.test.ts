// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  askTrader,
  dismissToast,
  hello,
  isPanelOpen,
  isPanelShown,
  layout,
  market,
  marketStatus,
  notify,
  position,
  question,
  status,
  toasts,
  trade,
} from "../src/state.ts";
import { EMPTY_TRADE, openPage, positionOf } from "./fake_page.ts";

beforeEach(() => {
  vi.useFakeTimers();
  openPage();
});
afterEach(() => vi.useRealTimers());

const about = { title: "Sure?", text: "", yes: "Yes", isHeld: false };

test("good news disappears sooner than bad news", () => {
  notify("info", "Connected");
  notify("bad", "No stop");

  vi.advanceTimersByTime(5000);
  expect(toasts.value.map((toast) => toast.text)).toEqual(["No stop"]);
  vi.advanceTimersByTime(8000);
  expect(toasts.value).toEqual([]);
});

test("only the newest four messages stay", () => {
  for (const text of ["1", "2", "3", "4", "5"]) notify("info", text);

  expect(toasts.value.map((toast) => toast.text)).toEqual(["2", "3", "4", "5"]);
});

test("a message can be sent away", () => {
  notify("info", "a");
  dismissToast(toasts.value[0]?.id ?? 0);

  expect(toasts.value).toEqual([]);
});

test("a second question answers the first one with no", async () => {
  const first = askTrader(about);
  const second = askTrader({ ...about, title: "Really?" });
  question.value?.answer(true);

  expect([await first, await second]).toEqual([false, true]);
  expect(question.value).toBeNull();
});

test("the status of the market is the one of the symbol on the charts", () => {
  const [open, closed] = [true, false].map((isOpen) => ({ isOpen, until: 5, isStale: false }));
  if (open === undefined || closed === undefined || market.value === null) throw new Error("no market");
  status.value = { t: "status", feed: "ready", reason: "", markets: { MES: open, NQ: closed } };
  expect(marketStatus.value).toBe(open);

  market.value = { ...market.value, symbol: "NQ" };
  expect(marketStatus.value).toBe(closed);

  market.value = null;
  expect(marketStatus.value).toBeUndefined();
});

test("the position is the one in the contract on the charts", () => {
  trade.value = { ...EMPTY_TRADE, positions: [{ ...positionOf(3), contractId: 99 }, positionOf(1)] };
  expect(position.value?.quantity).toBe(1);

  trade.value = { ...EMPTY_TRADE, positions: [{ ...positionOf(3), contractId: 99 }] };
  expect(position.value).toBeNull();
});

test("the panel is there on every screen that has room for it, on a phone when the trader has opened it", () => {
  for (const wide of ["wide", "middle"] as const) {
    layout.value = wide;
    expect(isPanelShown.value).toBe(true);
  }

  layout.value = "phone";
  expect(isPanelShown.value).toBe(false);
  isPanelOpen.value = true;
  expect(isPanelShown.value).toBe(true);
});

test("who may only look has no panel, whatever was open", () => {
  layout.value = "phone";
  isPanelOpen.value = true;
  if (hello.value !== null) hello.value = { ...hello.value, canTrade: false };

  expect(isPanelShown.value).toBe(false);
});
