// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { Orders } from "../../src/panel/orders.tsx";
import type { Group, Leg, Trade } from "../../src/protocol.ts";
import { ask, bid, connection, lastPrice, toasts, trade } from "../../src/state.ts";
import { answerQuestion, EMPTY_TRADE, positionOf } from "../fake_page.ts";
import { group, leg, longTrade, openGroup, tradeOf, waitingGroup } from "../orders/build.ts";
import { click, openStage, type Stage, strike, typeInto } from "./stage.ts";

const open = (value: Trade): Stage => openStage(<Orders />, () => (trade.value = value));
const rows = (stage: Stage): readonly (string | null)[] =>
  stage.all(".order-row").map((row) => `${row.querySelector(".order-name")?.textContent} | ${row.querySelector("input")?.value ?? "-"} | ${row.querySelector(".order-state")?.textContent}`);
const field = (stage: Stage, label: string): HTMLInputElement => stage.get<HTMLInputElement>(`input[aria-label="${label}"]`);
const show = (stage: Stage, groups: readonly Group[]): void => stage.frame(() => (trade.value = longTrade({ groups })));
const movedStop = (values: Partial<Leg>): readonly Group[] => [group("o", [leg(12, "stop", 27614, { quantity: 2, ...values })])];

test("without orders there is no list", () => {
  expect(open(EMPTY_TRADE).root.childElementCount).toBe(0);
});

test("one row for each line, with name, price, contracts and what is special about it", () => {
  const stage = open(tradeOf([openGroup(), waitingGroup()]));

  expect(rows(stage)).toEqual([
    "Buy stop 1 | 6912.00 | ",
    "Stop 2 | 6903.50 | ",
    "Stop 1 | 6907.75 | waits for the entry",
    "Target 2 | 6917.75 | ",
    "Target 1 | 6920.50 | waits for the entry",
  ]);
  expect(stage.all(".order-row").map((row) => row.dataset["role"])).toEqual(["entry", "stop", "stop", "target", "target"]);
});

test("what the broker said about an order stands behind it", () => {
  const stage = open(longTrade({ groups: movedStop({ note: "Price does not conform" }) }));

  expect(stage.get(".order-row").title).toBe("Price does not conform");
  expect(open(longTrade()).get(".order-row").title).toBe("");
});

test("an order at the market has no price", () => {
  const stage = open(tradeOf([group("a", [leg(7, "exit", null, { type: "MKT" })])]));

  expect(rows(stage)).toEqual(["Sell to close 1 | - | "]);
  expect(stage.text(".order-market")).toBe("at market");
});

// --- another price ---

test("a typed price goes out with Enter, stays in its field, and the row says that it is on its way", async () => {
  const stage = open(longTrade());

  typeInto(field(stage, "Price of Stop 2"), "6905");
  expect(stage.server.commands).toEqual([]);
  strike(field(stage, "Price of Stop 2"), "Enter");
  await stage.pass(0);

  expect(stage.server.commands).toEqual([{ c: "move", orderIds: [12], price: 27620 }]);
  expect(rows(stage)[0]).toBe("Stop 2 | 6905.00 | changing");

  show(stage, movedStop({ asked: 27620, status: "changing" }));
  expect(rows(stage)).toEqual(["Stop 2 | 6905.00 | changing"]);
  expect(stage.get(".order-state").title).toBe("The broker still has 6903.50.");

  show(stage, movedStop({ price: 27620 }));
  expect(rows(stage)).toEqual(["Stop 2 | 6905.00 | "]);
  expect(stage.get(".order-state").title).toBe("");
});

test("an order whose price the broker has not told yet shows the one it was sent with", () => {
  const stage = open(longTrade({ groups: movedStop({ price: null, asked: 27620, status: "sending" }) }));

  expect(rows(stage)).toEqual(["Stop 2 | 6905.00 | sending"]);
  expect(stage.get(".order-state").title).toBe("");
});

test("a refused price turns back", async () => {
  const stage = open(longTrade());
  stage.server.answer = { ok: false, code: "not_possible", text: "The trade is being closed." };

  typeInto(field(stage, "Price of Stop 2"), "6905");
  strike(field(stage, "Price of Stop 2"), "Enter");
  await stage.pass(0);
  stage.frame();

  expect(rows(stage)[0]).toBe("Stop 2 | 6903.50 | ");
  expect(toasts.value.map(({ text }) => text)).toEqual(["The trade is being closed."]);
});

test("a price that would be filled at once is not sent; the page says what to use instead", () => {
  const stage = open(longTrade());

  typeInto(field(stage, "Price of Stop 2"), "6911");
  stage.frame(() => field(stage, "Price of Stop 2").blur());

  expect(stage.server.commands).toEqual([]);
  expect(field(stage, "Price of Stop 2").value).toBe("6903.50");
  expect(toasts.value.map(({ text }) => text)).toEqual(["The stop must stay below the market. To get out now, use Close."]);
});

test.each(["6905.10", "605", "abc"])("%s is no price: the order stays where it is, and the page says why", (text) => {
  const stage = open(longTrade());

  typeInto(field(stage, "Price of Stop 2"), text);
  strike(field(stage, "Price of Stop 2"), "Enter");

  expect(stage.server.commands).toEqual([]);
  expect(field(stage, "Price of Stop 2").value).toBe("6903.50");
  expect(toasts.value.map(({ text }) => text)).toEqual(["Price: a multiple of 0.25 near the market."]);
});

test("the market of this moment counts, not the one that was painted", () => {
  const stage = open(longTrade());
  typeInto(field(stage, "Price of Stop 2"), "6909");

  [lastPrice.value, bid.value, ask.value] = [27630, 27630, 27631];
  strike(field(stage, "Price of Stop 2"), "Enter");

  expect(stage.server.commands).toEqual([]);
});

test("less protection has to be confirmed; the price waits in the field until then", async () => {
  const stage = open(longTrade());

  typeInto(field(stage, "Price of Stop 2"), "6900");
  strike(field(stage, "Price of Stop 2"), "Enter");
  stage.frame();
  expect(field(stage, "Price of Stop 2").value).toBe("6900.00");
  expect(answerQuestion(false)).toBe("Move the stop further away?");
  await stage.pass(0);
  stage.frame();

  expect(stage.server.commands).toEqual([]);
  expect(field(stage, "Price of Stop 2").value).toBe("6903.50");
});

test("news of the server leaves alone what is being typed, also when orders around it come and go", () => {
  const stage = open(tradeOf([openGroup(), waitingGroup()]));
  const stop = field(stage, "Price of Stop 2");
  typeInto(stop, "690");

  stage.frame(() => (trade.value = longTrade({ groups: movedStop({ price: 27616 }) })));

  expect(field(stage, "Price of Stop 2")).toBe(stop);
  expect(stop.value).toBe("690");
  strike(stop, "Escape");
  expect(stop.value).toBe("6904.00");
});

test("an order that is filled while its price is being typed sends nothing", () => {
  const stage = open(longTrade());
  typeInto(field(stage, "Price of Stop 2"), "6905");

  stage.frame(() => (trade.value = EMPTY_TRADE));

  expect(stage.server.commands).toEqual([]);
  expect(stage.all(".order-row")).toHaveLength(0);
});

test("an order of the other account can have the same number: it gets nothing of what is being typed", async () => {
  const stage = open(longTrade());
  typeInto(field(stage, "Price of Stop 2"), "6905");

  stage.frame(() => (trade.value = longTrade({ account: "real" })));
  const stop = field(stage, "Price of Stop 2");
  expect(stop.value).toBe("6903.50");
  strike(stop, "Enter");
  await stage.pass(0);

  expect(stage.server.commands).toEqual([]);
});

test.each<[string, Partial<Leg>]>([
  ["sending", { status: "sending" }],
  ["cancelling", { status: "cancelling" }],
  ["unknown", { status: "unknown" }],
])("the price of an order that is %s cannot be changed", (_, values) => {
  const stage = open(longTrade({ groups: movedStop(values) }));

  expect(field(stage, "Price of Stop 2").disabled).toBe(true);
});

test("without the connection, and while the position is being closed, nothing can be changed", () => {
  const stage = open(longTrade());
  const cancel = (): HTMLButtonElement => stage.key("Cancel Stop 2");

  stage.frame(() => (connection.value = "lost"));
  expect([field(stage, "Price of Stop 2").disabled, cancel().disabled, cancel().title]).toEqual([true, true, "Not connected to the server."]);

  stage.frame(() => {
    connection.value = "live";
    trade.value = longTrade({ groups: [{ ...openGroup(), isClosing: true }] });
  });
  expect([field(stage, "Price of Stop 2").disabled, cancel().disabled, cancel().title]).toEqual([true, true, "The position is being closed."]);
});

test("the orders of a trade of which a part is being closed belong to the desk", () => {
  const stage = open(longTrade({ groups: [{ ...openGroup(), isShrinking: true }] }));

  expect(field(stage, "Price of Stop 2").disabled).toBe(true);
  expect(stage.key("Cancel Target 2").title).toBe("A part of the position is being closed.");
});

test("a trade that is being closed does not hold up the orders of the others", () => {
  const stage = open(tradeOf([{ ...openGroup(), isClosing: true }, waitingGroup()]));

  expect(stage.key("Cancel Stop 2").disabled).toBe(true);
  expect(stage.key("Cancel Buy stop 1").disabled).toBe(false);
  expect(field(stage, "Price of Buy stop 1").disabled).toBe(false);
});

// --- cancel and fill now ---

test("cancelling a target happens at once, taking the stop away has to be confirmed", async () => {
  const stage = open(longTrade());

  click(stage.key("Cancel Target 2"));
  await stage.pass(0);
  expect(stage.server.commands).toEqual([{ c: "cancel", orderIds: [11], force: false }]);

  click(stage.key("Cancel Stop 2"));
  expect(answerQuestion(true)).toBe("Remove the stop?");
  await stage.pass(0);
  expect(stage.server.commands.at(-1)).toEqual({ c: "cancel", orderIds: [12], force: true });
});

test("a waiting entry can be filled now; several at one price have to be taken one by one", async () => {
  const stage = open(tradeOf([waitingGroup()]));

  click(stage.key("Fill now"));
  await stage.pass(0);
  expect(stage.server.commands).toEqual([{ c: "toMarket", orderId: 1 }]);

  stage.frame(() => (trade.value = tradeOf([waitingGroup(), waitingGroup("x", 21)])));
  expect(rows(stage)[0]).toBe("Buy stop 2 | 6912.00 | ");
  expect(stage.all(".order-fill")).toHaveLength(0);
});

const OFFLINE = "Orders are not connected.";
const BLOCKED = "3 losing trades today, no more entries";

test.each<[string, Partial<Trade>]>([
  [OFFLINE, { link: "down" }],
  [BLOCKED, { day: { ...EMPTY_TRADE.day, blocked: BLOCKED } }],
  // The desk would withdraw the entry first, and then send nothing in its place.
  ["There is a position in the other direction.", { positions: [positionOf(-1)] }],
])("Fill now is as impossible as any other entry: %s", (why, values) => {
  const stage = open(tradeOf([waitingGroup()], values));

  expect([stage.key("Fill now").disabled, stage.key("Fill now").title]).toEqual([true, why]);
});

test("Fill now needs a market between the stop and the target of the entry", () => {
  const stage = open(tradeOf([waitingGroup()]));
  const why = (price: number): string => {
    stage.frame(() => (lastPrice.value = price));
    return stage.key("Fill now").title;
  };

  expect([27632, 27631, 27681, 27682].map(why)).toEqual([
    "It becomes a market order",
    "The market has reached its stop.",
    "It becomes a market order",
    "The market has reached its target.",
  ]);
});

test("more in the direction of the position can be filled now", () => {
  const stage = open(tradeOf([waitingGroup()], { positions: [positionOf(1)] }));

  expect(stage.key("Fill now").disabled).toBe(false);
});

test("an entry that goes to the market already has no Fill now", () => {
  const stage = open(tradeOf([group("w", [leg(1, "entry", null, { type: "MKT" })], { open: 0 })]));

  expect(rows(stage)).toEqual(["Buy market 1 | - | "]);
  expect(stage.all(".order-fill")).toHaveLength(0);
});

test("an entry that is still being sent has no Fill now yet", () => {
  const stage = open(tradeOf([group("w", [leg(1, "entry", 27648, { status: "sending" })], { open: 0 })]));

  expect(stage.all(".order-fill")).toHaveLength(0);
});

test("while an entry goes to another price it has no Fill now", async () => {
  const stage = open(tradeOf([waitingGroup()]));

  typeInto(field(stage, "Price of Buy stop 1"), "6913");
  strike(field(stage, "Price of Buy stop 1"), "Enter");
  await stage.pass(0);
  stage.frame();

  expect(rows(stage)[0]).toBe("Buy stop 1 | 6913.00 | changing");
  expect(stage.all(".order-fill")).toHaveLength(0);
});
