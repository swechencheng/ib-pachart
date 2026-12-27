// @vitest-environment happy-dom
import { beforeEach, expect, test } from "vitest";
import { chosenQuantity, chosenRule, isReversing } from "../../src/settings.ts";
import { hello, market, pad, question, toasts, trade } from "../../src/state.ts";
import * as actions from "../../src/trade/actions.ts";
import type { OrderLine } from "../../src/trade/lines.ts";
import { answerQuestion, EMPTY_TRADE, type FakeServer, NASDAQ, openPage, PAD, positionOf, SIGNAL_BAR } from "../fake_page.ts";
import { group, leg, longTrade } from "../orders/build.ts";

let server: FakeServer;
beforeEach(() => {
  server = openPage();
});

const stop: OrderLine = {
  key: "stop-3",
  orderIds: [3, 6],
  groupIds: ["a", "b"],
  role: "stop",
  side: -1,
  type: "STP",
  quantity: 2,
  price: 27620,
  asked: null,
  status: "working",
  note: "",
  entry: 27640,
  isWaiting: false,
};

test("a key that took a picture when it was pressed sends the picture, whatever has changed since", async () => {
  trade.value = { ...EMPTY_TRADE, positions: [positionOf(2)] };
  const pressed = actions.shownNow();
  trade.value = { ...EMPTY_TRADE, positions: [positionOf(1)] };
  pad.value = { ...PAD, now: { ...SIGNAL_BAR, time: 3300, buy: [27700, 27690, null] }, close: null };
  chosenQuantity.value = { paper: 4 };
  isReversing.value = true;
  chosenRule.value = { mode: "bar", ticks: { ES: 5 }, r: 3 };

  await actions.enterSignal(1, "now", pressed);
  await actions.enterSignal(1, "close", pressed);
  await actions.enterMarket(-1, pressed);
  await actions.enterAt(-1, "LMT", 27690, pressed);
  await actions.enterPair(27660, 27590, pressed);
  await actions.closePosition(null, pressed);

  const same = { symbol: "MES", contractId: 11, position: 2, quantity: 1 };
  const asked = { rule: { mode: "swing", ticks: 20, r: 2 }, reverse: false };
  expect(server.commands).toMatchObject([
    { c: "signal", ...same, ...asked, when: "now", bar: SIGNAL_BAR.time, entry: 27648, stop: 27631 },
    { c: "signal", ...same, ...asked, when: "close", bar: 3300, entry: 27648, stop: 27631 },
    { c: "market", ...same, ...asked },
    { c: "at", ...same, ...asked, price: 27690 },
    { c: "pair", ...same },
    { c: "close", symbol: "MES", position: 2, quantity: null },
  ]);
});

test("a picture can ask for a reversal that the switch does not", async () => {
  trade.value = { ...EMPTY_TRADE, positions: [positionOf(1)] };

  await actions.enterMarket(-1, { ...actions.shownNow(), isReversing: true });

  expect(server.commands[0]).toMatchObject({ c: "market", side: -1, position: 1, reverse: true });
  expect(isReversing.value).toBe(false);
});

test("a signal entry sends exactly what the key showed", async () => {
  expect(await actions.enterSignal(1, "now")).toBe(true);

  expect(server.commands).toEqual([
    {
      c: "signal",
      symbol: "MES",
      contractId: 11,
      position: 0,
      quantity: 1,
      side: 1,
      when: "now",
      bar: SIGNAL_BAR.time,
      entry: 27648,
      stop: 27631,
      rule: { mode: "swing", ticks: 20, r: 2 },
      reverse: false,
    },
  ]);
});

test("an entry has the distances of the index on the chart", async () => {
  market.value = NASDAQ;

  await actions.enterMarket(1);

  expect(server.commands).toMatchObject([{ c: "market", symbol: "NQ", rule: { mode: "swing", ticks: 80, r: 2 } }]);
});

test("the ticket's choices go into the command, but never more contracts than allowed", async () => {
  chosenQuantity.value = { paper: 9 };
  chosenRule.value = { mode: "ticks", ticks: { ES: 12 }, r: 1 };
  isReversing.value = true;
  trade.value = { ...EMPTY_TRADE, positions: [positionOf(1)] };

  await actions.enterMarket(-1);

  expect(server.commands[0]).toMatchObject({
    c: "market",
    side: -1,
    position: 1,
    quantity: 5,
    rule: { mode: "ticks", ticks: 12, r: 1 },
    reverse: true,
  });
});

test("an entry at a price and a pair carry their prices", async () => {
  await actions.enterAt(1, "LMT", 27600);
  await actions.enterPair(27660, 27590);

  expect(server.commands[0]).toMatchObject({ c: "at", side: 1, type: "LMT", price: 27600, stop: null, target: null });
  expect(server.commands[1]).toMatchObject({ c: "pair", upper: 27660, lower: 27590, quantity: 1 });
});

test("without a signal bar, a contract or the right to trade nothing is sent", async () => {
  pad.value = null;
  expect(await actions.enterSignal(1, "now")).toBe(false);
  market.value = null;
  expect(await actions.enterMarket(1)).toBe(false);
  openPage();
  hello.value = hello.value && { ...hello.value, canTrade: false };
  expect(await actions.enterMarket(1)).toBe(false);

  expect(server.commands).toEqual([]);
});

test("a tighter stop moves at once, all orders of the line together", async () => {
  await actions.moveLine(stop, 27625);

  expect(server.commands).toEqual([{ c: "move", orderIds: [3, 6], price: 27625 }]);
});

test("a looser stop moves only after a yes that names the extra risk", async () => {
  const refused = actions.moveLine(stop, 27616);
  expect(String(question.value?.text)).toBe("From 6905.00 to 6904.00. That risks $10.00 more.");
  answerQuestion(false);
  expect(await refused).toBe(false);
  expect(server.commands).toEqual([]);

  const agreed = actions.moveLine(stop, 27616);
  answerQuestion(true);
  expect(await agreed).toBe(true);
  expect(server.commands).toHaveLength(1);
});

test("the question about a looser stop says what a yes would do now: the stop can trail while it is open", async () => {
  const stopsAt = (first: number, second: number): void => {
    trade.value = { ...EMPTY_TRADE, groups: [group("a", [leg(3, "stop", first)]), group("b", [leg(6, "stop", second)])] };
  };
  const text = (): string => String(question.value?.text);
  stopsAt(27620, 27620);
  const agreed = actions.moveLine(stop, 27616);

  stopsAt(27624, 27624);
  expect(text()).toBe("From 6906.00 to 6904.00. That risks $20.00 more.");
  stopsAt(27624, 27620);
  expect(text()).toBe("From 6906.00 and 6905.00 to 6904.00. That risks $15.00 more.");
  trade.value = { ...EMPTY_TRADE, groups: [group("a", [leg(3, "stop", 27620, { quantity: 4, filled: 3 })])] };
  expect(text()).toBe("From 6905.00 to 6904.00. That risks $5.00 more.");
  trade.value = EMPTY_TRADE;
  expect(text()).toBe("From 6905.00 to 6904.00. That risks $10.00 more.");

  answerQuestion(true);
  expect(await agreed).toBe(true);
  expect(server.commands).toEqual([{ c: "move", orderIds: [3, 6], price: 27616 }]);
});

test("a line that is dropped where it was sends nothing", async () => {
  expect(await actions.moveLine(stop, 27620)).toBe(false);
  expect(await actions.moveLine({ ...stop, asked: 27622 }, 27622)).toBe(false);

  expect(server.commands).toEqual([]);
});

test("the stop of an open position is only taken away after a yes", async () => {
  const cancelled = actions.cancelLine(stop);
  expect(answerQuestion(true)).toBe("Remove the stop?");
  await cancelled;
  await actions.cancelLine({ ...stop, status: "changing", isWaiting: true });
  await actions.cancelLine({ ...stop, role: "entry" });

  expect(server.commands).toEqual([
    { c: "cancel", orderIds: [3, 6], force: true },
    { c: "cancel", orderIds: [3, 6], force: false },
    { c: "cancel", orderIds: [3, 6], force: false },
  ]);
});

test("orders that the ledger does not know go after a yes, but never one that it has come to know as the stop of a position", async () => {
  const [kept, cancelled] = [actions.cancelStrangers([7, 8]), actions.cancelStrangers([7, 8])];
  expect(answerQuestion(true)).toBe("Remove the orders?");

  expect([await kept, await cancelled]).toEqual([false, true]);
  expect(server.commands).toEqual([{ c: "cancel", orderIds: [7, 8], force: false }]);
});

test("whoever takes the stop away hears that the target goes with it", () => {
  const nakedStop = [group("a", [leg(3, "stop", 27620)])];
  const isTold = (groupId: string): boolean | undefined => {
    void actions.cancelLine({ ...stop, groupIds: [groupId] });
    const text = String(question.value?.text);
    answerQuestion(false);
    return text.startsWith("The broker cancels its target as well.");
  };

  trade.value = longTrade();
  expect([isTold("o"), isTold("another")]).toEqual([true, false]);
  trade.value = longTrade({ groups: nakedStop });
  expect(isTold("a")).toBe(false);
});

test("closing names the position the page showed", async () => {
  expect(await actions.closePosition(null)).toBe(false);
  trade.value = { ...EMPTY_TRADE, positions: [positionOf(-2)] };

  await actions.closePosition(1);

  expect(server.commands).toEqual([{ c: "close", symbol: "MES", position: -2, quantity: 1 }]);
});

test("the smaller commands", async () => {
  await actions.disarm("x");
  await actions.fillNow(4);
  await actions.flatten("MES");
  await actions.breakEven();
  await actions.setTrail("bar");
  await actions.protect("g");
  await actions.settle("g", 4, null);
  await actions.closedElsewhere({ contractId: 11, quantity: 1 }, 27640);
  await actions.keepPosition(true);
  await actions.overrideLimits();
  await actions.rollNow("MES");

  expect(server.commands.map((command) => command.c)).toEqual([
    "disarm",
    "toMarket",
    "flatten",
    "breakEven",
    "trail",
    "protect",
    "settle",
    "closedElsewhere",
    "keepPosition",
    "override",
  ]);
  expect(server.calls).toEqual(["roll MES"]);
});

test("a refusal is shown with the server's words", async () => {
  server.answer = { ok: false, code: "limit", text: "Three losing trades today" };

  expect(await actions.enterMarket(1)).toBe(false);

  expect(toasts.value.map((toast) => [toast.level, toast.text])).toEqual([["warn", "Three losing trades today"]]);
});

test("an unknown outcome is bad news", async () => {
  server.answer = { ok: false, code: "unknown_outcome", text: "No answer" };

  await actions.enterMarket(1);

  expect(toasts.value[0]?.level).toBe("bad");
});

test("the real account needs a key that is held, going back does not", async () => {
  const refused = actions.switchAccount("real");
  expect(question.value?.isHeld).toBe(true);
  answerQuestion(false);
  expect(await refused).toBe(false);

  const agreed = actions.switchAccount("real");
  answerQuestion(true);
  await agreed;
  await actions.switchAccount("paper");

  expect(server.calls).toEqual(["account real true", "account paper false"]);
});
