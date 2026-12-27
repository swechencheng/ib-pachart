// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { live } from "../../src/data/live.ts";
import { timeText } from "../../src/format.ts";
import { SignalPad } from "../../src/panel/pad.tsx";
import { lastPrice, market, pad, trade } from "../../src/state.ts";
import { chooseRule } from "../../src/trade/rule.ts";
import { EMPTY_TRADE, PAD, SIGNAL_BAR } from "../fake_page.ts";
import { openStage, type Stage } from "./stage.ts";

const candle = (stage: Stage, state: "final" | "running"): HTMLElement => stage.get(`[data-state="${state}"]`);
const labels = (stage: Stage, state: "final" | "running"): readonly (string | null)[] =>
  [...candle(stage, state).querySelectorAll("text")].map((label) => label.textContent);
const isOld = (stage: Stage): boolean => stage.get(".pad").dataset["old"] === "true";

test("the last bar on the left, the running one on the right; buy above them and sell below", () => {
  const stage = openStage(<SignalPad />);

  expect(stage.all(".pad-name").map((name) => name.textContent)).toEqual([
    `Last bar${timeText(3000)}`,
    `This bar${timeText(3300)}`,
  ]);
  expect(stage.all(".pad > *").map((item) => item.querySelector(".order-key-name")?.textContent ?? item.getAttribute("class"))).toEqual([
    "pad-name",
    "pad-name",
    "Buy stop",
    "Buy at close",
    "pad-bars",
    "Sell stop",
    "Sell at close",
  ]);
});

test("the candles are the real bars, with their highs and lows in words", () => {
  const stage = openStage(<SignalPad />);

  expect(labels(stage, "final")).toEqual(["6911.75", "6908.00"]);
  expect(labels(stage, "running")).toEqual(["6911.75", "6908.00"]);
  expect(candle(stage, "final").dataset["direction"]).toBe("up");
  expect(candle(stage, "running").dataset["direction"]).toBe("down");
});

test("a body stands in the middle of its wick, and the prices on its right", () => {
  const stage = openStage(<SignalPad />);
  const number = (item: Element | null, name: string): number => Number(item?.getAttribute(name));

  for (const which of ["final", "running"] as const) {
    const [wick, body, label] = ["line", "rect", "text"].map((tag) => candle(stage, which).querySelector(tag));
    const [left, width] = [number(body ?? null, "x"), number(body ?? null, "width")];
    expect(left + width / 2).toBe(number(wick ?? null, "x1"));
    expect(width).toBeGreaterThan(10);
    expect(number(label ?? null, "x")).toBeGreaterThan(left + width);
  }
});

test("the running candle follows the price without being built anew", () => {
  const stage = openStage(<SignalPad />);
  const nodes = stage.all("*");
  const body = candle(stage, "running").querySelector("rect");
  const before = body?.getAttribute("y");

  stage.frame(() => {
    live.store.put([{ time: 3300, open: 27645, high: 27655, low: 27632, close: 27655 }]);
    lastPrice.value = 27655;
  });

  expect(labels(stage, "running")).toEqual(["6913.75", "6908.00"]);
  expect(candle(stage, "running").dataset["direction"]).toBe("up");
  expect(body?.getAttribute("y")).not.toBe(before);
  expect(stage.all("*")).toEqual(nodes);
});

test("before the first trade of the next bar its place is empty, and it fills again", () => {
  const stage = openStage(<SignalPad />);

  stage.frame(() => (pad.value = { ...PAD, close: null }));
  expect(candle(stage, "running").getAttribute("display")).toBe("none");
  expect(candle(stage, "final").getAttribute("display")).toBe("inline");
  expect(stage.all(".pad-name").at(-1)?.textContent).toBe("This bar");

  stage.frame(() => (pad.value = PAD));
  expect(candle(stage, "running").getAttribute("display")).toBe("inline");
});

test("without a chart there are names and no numbers", () => {
  const stage = openStage(<SignalPad />);

  stage.frame(() => {
    market.value = null;
    pad.value = null;
  });

  expect(labels(stage, "final")).toEqual(["", ""]);
  expect(stage.all(".pad-name").map((name) => name.textContent)).toEqual(["Last bar", "This bar"]);
});

// --- prices of an old rule ---

test("another stop: the old prices are dimmed until the server has sent the new ones", async () => {
  const stage = openStage(<SignalPad />);
  expect(isOld(stage)).toBe(false);

  stage.frame(() => chooseRule({ mode: "bar" }));
  expect(isOld(stage)).toBe(true);

  stage.frame(() => (pad.value = { ...PAD, now: { ...SIGNAL_BAR, buy: [27648, 27640, 27664] } }));
  expect(isOld(stage)).toBe(false);
  await stage.pass(1000);
  expect(isOld(stage)).toBe(false);
});

test("equal prices are not sent again, so the old ones count as new after half a second", async () => {
  const stage = openStage(<SignalPad />);
  stage.frame(() => chooseRule({ mode: "ticks", ticks: 17 }));

  // Every message of the desk brings the default rule again. That is no change.
  const symbols = { MES: { maxChaseTicks: 4, rule: { mode: "bar", ticks: 5, r: 1 } } } as const;
  stage.frame(() => (trade.value = { ...EMPTY_TRADE, limits: { ...EMPTY_TRADE.limits, symbols } }));
  expect(isOld(stage)).toBe(true);
  await stage.pass(500);

  expect(isOld(stage)).toBe(false);
});

test("another target changes nothing on the keys", () => {
  const stage = openStage(<SignalPad />);

  stage.frame(() => chooseRule({ r: 3 }));
  expect(isOld(stage)).toBe(false);

  stage.frame(() => chooseRule({ r: 3, ticks: 40 })); // the distance is not in use
  expect(isOld(stage)).toBe(false);
});

test("the answer was faster than the next frame", () => {
  const stage = openStage(<SignalPad />);

  stage.frame(() => {
    chooseRule({ mode: "bar" });
    pad.value = { ...PAD, now: { ...SIGNAL_BAR, buy: [27648, 27640, 27664] } };
  });

  expect(isOld(stage)).toBe(false);
});

// --- bars that are over ---

test("the running bar is over and a gap in it keeps the server waiting: its prices are dimmed until the next ones are here", async () => {
  const stage = openStage(<SignalPad />);
  const at = async (now: number): Promise<boolean> => {
    stage.server.now = now;
    await stage.pass(1000);
    return isOld(stage);
  };

  expect(await at(3602)).toBe(false); // so long it takes at the end of every bar
  expect(await at(3603)).toBe(true);

  stage.frame(() => (pad.value = { ...PAD, now: { ...SIGNAL_BAR, time: 3300 }, close: { ...SIGNAL_BAR, time: 3600 } }));
  expect(isOld(stage)).toBe(false);
});

test("a closed market has no running bar, and the last one stays as it is", async () => {
  const stage = openStage(<SignalPad />);
  stage.frame(() => (pad.value = { ...PAD, close: null }));

  stage.server.now = 90_000;
  await stage.pass(1000);

  expect(isOld(stage)).toBe(false);
});
