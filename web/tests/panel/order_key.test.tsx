// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { OrderKey } from "../../src/panel/order_key.tsx";
import { followPointer } from "../../src/panel/pointing.ts";
import type { Armed } from "../../src/protocol.ts";
import { chosenQuantity, chosenRule, isReversing } from "../../src/settings.ts";
import { ask, bid, connection, draftPrice, lastPrice, market, pad, preview, toasts, trade } from "../../src/state.ts";
import { CONTRACT, EMPTY_TRADE, MES, PAD, positionOf, RULE, SIGNAL_BAR } from "../fake_page.ts";
import { longTrade } from "../orders/build.ts";
import { click, openStage, pointAt, pressDown, pressEnter, release, type Stage } from "./stage.ts";

const base = { symbol: "MES", contractId: CONTRACT.id, position: 0, quantity: 1, rule: RULE, reverse: false };
const armed = (id: string): Armed => ({ id, symbol: "MES", side: 1, quantity: 1, bar: 3300, rule: RULE, reverse: false });

function openKeys(prepare: () => void = () => {}): Stage {
  return openStage(
    <>
      <OrderKey kind="now" side={1} />
      <OrderKey kind="close" side={1} />
      <OrderKey kind="market" side={-1} />
      <OrderKey kind="price" side={1} />
    </>,
    prepare,
  );
}
const isFresh = (key: HTMLElement): boolean => key.dataset["fresh"] === "true";

test("a stop behind the last bar is sent as it stands on the key", () => {
  const stage = openKeys();
  const key = stage.key("Buy stop");
  expect(key.textContent).toBe("Buy stop6912.00$21.25");

  click(key);

  expect(stage.server.commands).toEqual([
    { c: "signal", ...base, side: 1, when: "now", bar: 3000, entry: 27648, stop: 27631 },
  ]);
});

test("everything in the command is what was painted when the pointer went down", () => {
  const stage = openKeys();

  pressDown(stage.key("Buy stop"));
  stage.frame(() => {
    pad.value = { ...PAD, now: { time: 3300, buy: [27660, 27640, null], sell: [27640, 27660, null] }, close: null };
    chosenQuantity.value = { paper: 3 };
    chosenRule.value = { mode: "bar", ticks: { ES: 20 }, r: 1 };
    trade.value = { ...EMPTY_TRADE, positions: [positionOf(1)] };
  });
  release(stage.get('[data-when="now"]'));

  expect(stage.server.commands).toEqual([
    { c: "signal", ...base, side: 1, when: "now", bar: 3000, entry: 27648, stop: 27631 },
  ]);
});

test("the running bar arms an entry, and a second press takes it back", async () => {
  const stage = openKeys();
  const key = stage.key("Buy at close");
  expect(key.getAttribute("aria-pressed")).toBe("false");
  click(key);
  expect(stage.server.commands.at(-1)).toMatchObject({ c: "signal", when: "close", bar: 3300 });

  stage.frame(() => (trade.value = { ...EMPTY_TRADE, armed: [armed("a1"), armed("a2")] }));
  expect(key.getAttribute("aria-pressed")).toBe("true");
  expect(key.textContent).toBe("Armed to buy6912.00Cancel");
  await stage.pass(600);
  click(key);

  expect(stage.server.commands.slice(1)).toEqual([
    { c: "disarm", id: "a1" },
    { c: "disarm", id: "a2" },
  ]);
});

test("a double click arms once and does not take it back at once", async () => {
  const stage = openKeys();
  const key = stage.key("Buy at close");

  click(key);
  stage.frame(() => (trade.value = { ...EMPTY_TRADE, armed: [armed("a1")] }));
  await stage.pass(150);
  click(key);

  expect(stage.server.commands).toHaveLength(1);
});

test("a key that is off says why and sends nothing", () => {
  const stage = openKeys();
  stage.frame(() => (connection.value = "lost"));
  const key = stage.key("Buy stop");

  expect(key.disabled).toBe(true);
  expect(key.title).toBe("Not connected to the server.");
  pressDown(key);
  stage.frame(() => (connection.value = "live"));
  release(key);

  expect(key.title).toBe("");
  expect(stage.server.commands).toEqual([]);
});

test("buying and selling have their own colours, whatever the key is called", () => {
  const sideOf = (stage: Stage): readonly (string | undefined)[] => stage.all(".order-key").map((key) => key.dataset["side"]);
  const flat = sideOf(openKeys());

  expect(flat).toEqual(sideOf(openKeys(() => (trade.value = longTrade()))));
  expect(openKeys().key("Buy stop").dataset["side"]).toBe("buy");
  expect(openKeys().key("Sell").dataset["side"]).toBe("sell");
});

test("the stop has just closed the position: what was the exit a moment ago does not open a new one", async () => {
  const stage = openKeys(() => (trade.value = longTrade()));
  const key = stage.key("Exit");

  stage.frame(() => (trade.value = EMPTY_TRADE));
  expect(key.textContent).toBe("Sell6910.00");
  expect(isFresh(key)).toBe(true);
  click(key);
  await stage.pass(250);
  click(key);
  expect(stage.server.commands).toEqual([]);

  await stage.pass(50);
  expect(isFresh(key)).toBe(false);
  click(key);
  expect(stage.server.commands).toEqual([{ c: "market", ...base, side: -1 }]);
});

test("the same after a change of the symbol or the account, although the name stays", async () => {
  const stage = openKeys();
  const key = stage.key("Buy stop");

  stage.frame(() => (market.value = { symbol: "ES", instrument: { ...MES, symbol: "ES" }, contract: CONTRACT, roll: null }));
  expect(isFresh(key)).toBe(true);
  await stage.pass(300);
  expect(isFresh(key)).toBe(false);

  stage.frame(() => (trade.value = { ...EMPTY_TRADE, account: "real" }));
  expect(isFresh(key)).toBe(true);
});

test("new prices are no new meaning", () => {
  const stage = openKeys();

  stage.frame(() => {
    [bid.value, ask.value] = [27644, 27645];
    pad.value = { ...PAD, now: { ...SIGNAL_BAR, time: 3300, buy: [27660, 27640, null] }, close: null };
  });

  expect(isFresh(stage.key("Buy stop"))).toBe(false);
  expect(stage.key("Sell").textContent).toBe("Sell6911.00");
});

test("against the position at market: the reverse switch goes with the order", async () => {
  const stage = openKeys(() => {
    trade.value = longTrade();
    isReversing.value = true;
  });

  click(stage.key("Reverse"));

  expect(stage.server.commands).toEqual([{ c: "market", ...base, position: 2, side: -1, reverse: true }]);
});

// --- at a price ---

test("an order at a price is the one its name says; then its own line takes the place of the draft", async () => {
  const stage = openKeys(() => (draftPrice.value = 27600));
  expect(stage.key("Buy limit").textContent).toBe("Buy limit");

  click(stage.key("Buy limit"));
  await stage.pass(0);

  expect(stage.server.commands).toEqual([{ c: "at", ...base, side: 1, type: "LMT", price: 27600, stop: null, target: null }]);
  expect(draftPrice.value).toBeNull();
});

test("the market crosses the price while the pointer is down: still the order that was on the key", () => {
  const stage = openStage(<OrderKey kind="price" side={1} />, () => (draftPrice.value = 27641));

  pressDown(stage.key("Buy stop"));
  stage.frame(() => (lastPrice.value = 27645));
  release(stage.key("Buy limit"));

  expect(stage.server.commands).toMatchObject([{ c: "at", type: "STP", price: 27641 }]);
});

test("a refused order and a price the trader has moved on to stay where they are", async () => {
  const stage = openKeys(() => (draftPrice.value = 27600));
  stage.server.answer = { ok: false, code: "limit", text: "That would be 6 contracts, 5 are allowed." };
  click(stage.key("Buy limit"));
  await stage.pass(600);
  expect(draftPrice.value).toBe(27600);
  expect(toasts.value.map(({ text }) => text)).toEqual(["That would be 6 contracts, 5 are allowed."]);

  stage.server.answer = null;
  click(stage.key("Buy limit"));
  draftPrice.value = 27590;
  await stage.pass(0);

  expect(draftPrice.value).toBe(27590);
});

// --- the lines on the chart, and the work of a tick ---

test("pointing at a key shows its lines, and a press takes them away", () => {
  const stage = openKeys();
  const stop = followPointer();
  pointAt(stage.key("Buy stop"));
  expect(preview.value).toEqual({ side: 1, entry: 27648, stop: 27631, target: 27682, quantity: 1, isReversing: false });

  click(stage.key("Buy stop"));

  expect(preview.value).toBeNull();
  stop();
});

test("a screen reader hears all of it as one name", () => {
  const stage = openKeys(() => (trade.value = { ...EMPTY_TRADE, armed: [armed("a1")] }));

  expect(stage.all("button").map((key) => key.getAttribute("aria-label"))).toEqual([
    "Buy stop, 6912.00, risk $21.25",
    "Armed to buy, 6912.00, Cancel",
    "Sell, 6910.00, risk $10.00",
    "Buy limit",
  ]);
});

test("a tick changes one text and builds nothing new", async () => {
  const stage = openKeys();
  const nodes = stage.all("*");
  const changes: MutationRecord[] = [];
  const observer = new MutationObserver((records) => changes.push(...records));
  observer.observe(stage.root, { childList: true, characterData: true, attributes: true, subtree: true });

  stage.frame(() => (bid.value = 27639));
  await stage.pass(0);

  expect(stage.all("*")).toEqual(nodes);
  expect(stage.key("Sell").textContent).toBe("Sell6909.75");
  const kinds = changes.map(({ type, attributeName }) => attributeName ?? type);
  expect(kinds.toSorted()).toEqual(["aria-label", "characterData"]);
});

test("Enter on a focused key sends as well", () => {
  const stage = openKeys();

  pressEnter(stage.key("Buy stop"));

  expect(stage.server.commands).toHaveLength(1);
});
