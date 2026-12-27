import { expect, test, vi } from "vitest";
import { type Held, inHand, orderRows, type OrderRowFacts } from "../../src/orders/order_rows.ts";
import type { Row } from "../../src/orders/rows.ts";
import type { Group, Leg } from "../../src/protocol.ts";
import { type OrderLine, orderLines } from "../../src/trade/lines.ts";
import { CONTRACT, MES, positionOf } from "../fake_page.ts";
import { group, leg, openGroup, waitingGroup } from "./build.ts";

const grip = { move: vi.fn(), drop: vi.fn(), cancel: vi.fn() };

function rowsOf(groups: readonly Group[], values: Partial<OrderRowFacts> = {}): readonly Row[] {
  return orderRows(orderLines(groups, CONTRACT.id), {
    groups,
    position: positionOf(2),
    tickValue: MES.tickValue,
    grid: MES,
    wishes: new Map(),
    held: null,
    objection: "",
    obstacle: "",
    isBusy: () => false,
    cancel: vi.fn(),
    gripOf: () => grip,
    ...values,
  });
}

const only = (legValues: Partial<Leg>, values: Partial<OrderRowFacts> = {}): Row => {
  const [row] = rowsOf([group("a", [leg(1, "stop", 27614, { quantity: 2, ...legValues })])], values);
  if (row === undefined) throw new Error("the order has no row");
  return row;
};

const lineTexts = (row: Row): readonly string[] =>
  row.strokes.map((stroke) => `${stroke.price} ${stroke.dash} ${stroke.isThin ? "thin" : "full"} ${stroke.label}`);

test("a working order is a solid line with its price on the axis and its result on the chip", () => {
  const row = only({});

  expect(row).toMatchObject({ key: "stop-1", kind: "order", tone: "stop", price: 27614, state: "calm" });
  expect(row).toMatchObject({ name: "Stop 2", priceText: "6903.50", isPriceShown: false, amount: "−$47.50" });
  expect(lineTexts(row)).toEqual(["27614 solid full full"]);
});

test("the chip lies on the side of the line that is away from the market", () => {
  const sides = Object.fromEntries(rowsOf([waitingGroup(), openGroup()]).map((row) => [row.name, row.side]));

  expect(sides).toEqual({ "Buy stop 1": -1, "Target 1": -1, "Stop 1": 1, "Target 2": -1, "Stop 2": 1 });
});

test("exits that wait for their entry are thin and dashed, and say why", () => {
  const rows = rowsOf([waitingGroup()]);

  expect(rows.map(lineTexts)).toEqual([["27648 solid full full"], ["27682 dashed thin full"], ["27631 dashed thin full"]]);
  expect(rows.map(({ hint }) => hint)).toEqual(["", "Waits for the entry.", "Waits for the entry."]);
});

test("exits that wait are not taken for those of an open position while they are being changed", () => {
  const [entry, target, stop] = waitingGroup().legs;
  if (entry === undefined || target === undefined || stop === undefined) throw new Error("no such orders");
  const changing = { ...waitingGroup(), legs: [entry, target, { ...stop, asked: 27635, status: "changing" as const }] };

  const row = rowsOf([changing]).find(({ tone }) => tone === "stop");

  expect(row && lineTexts(row)).toEqual(["27631 dashed thin full", "27635 dashed thin hollow"]);
  expect(obstacleOf(row)).toBe("An entry never waits without a stop. Cancel the entry.");
});

test("a wished price is a dashed ghost, the line stays where the broker has it", () => {
  const row = only({ asked: 27620, status: "changing" });

  expect(lineTexts(row)).toEqual(["27614 solid full full", "27620 dashed thin hollow"]);
  expect(row).toMatchObject({ price: 27620, state: "pending", isPriceShown: true, priceText: "6905.00", amount: "−$32.50" });
});

test("a price that was dropped a moment ago counts before what the server says", () => {
  const row = only({ asked: 27620, status: "changing" }, { wishes: new Map([[1, 27625]]) });

  expect(lineTexts(row)).toEqual(["27614 solid full full", "27625 dashed thin hollow"]);
});

test("a wish for the confirmed price needs no ghost", () => {
  expect(lineTexts(only({}, { wishes: new Map([[1, 27614]]) }))).toEqual(["27614 solid full full"]);
});

test("an order the broker has not confirmed at all is only a ghost", () => {
  const row = only({ price: null, asked: 27614, status: "sending" });

  expect(lineTexts(row)).toEqual(["27614 dotted thin hollow"]);
  expect(row).toMatchObject({ price: 27614, amount: "sending", state: "pending", grip: null });
});

test.each([
  ["sending", "sending", "pending"],
  ["pending", "not at the exchange yet", "pending"],
  ["cancelling", "cancelling", "pending"],
  ["unknown", "outcome unknown", "unknown"],
] as const)("an order that is %s looks different and cannot be dragged", (status, amount, state) => {
  const row = only({ status });

  expect(row).toMatchObject({ amount, state, grip: null });
  expect(lineTexts(row)).toEqual(["27614 dotted thin full"]);
});

test.each(["working", "changing", "held"] as const)("an order that is %s can be dragged", (status) => {
  expect(only({ status }).grip).toBe(grip);
});

const obstacleOf = (row: Row | undefined): string | undefined => row?.keys[0]?.obstacle;

test("an entry that the exchange has not taken yet can be cancelled", () => {
  const [entry] = rowsOf([group("a", [leg(1, "entry", 27648, { status: "pending" })], { open: 0 })]);

  expect(obstacleOf(entry)).toBe("");
});

test("nothing can be done while the orders are not connected", () => {
  const row = only({}, { obstacle: "Orders are not connected." });

  expect(row.grip).toBeNull();
  expect(obstacleOf(row)).toBe("Orders are not connected.");
});

test("an order that closes the position belongs to the server", () => {
  const [row] = rowsOf([group("a", [leg(1, "exit", 27640, { quantity: 2 })])]);

  expect(row).toMatchObject({ name: "Sell to close 2", tone: "exit", grip: null });
  expect(obstacleOf(row)).toBe("The order that closes the position cannot be cancelled.");
});

test("the exits of a waiting entry can be moved, but only be cancelled with the entry", () => {
  const [entry, target, stop] = rowsOf([waitingGroup()]);

  expect([target?.grip, stop?.grip]).toEqual([grip, grip]);
  expect([entry, target, stop].map(obstacleOf)).toEqual([
    "",
    "Its stop would be cancelled with it. Cancel the entry.",
    "An entry never waits without a stop. Cancel the entry.",
  ]);
});

test("while a position is being closed its orders cannot be moved or cancelled, those of others can", () => {
  const rows = rowsOf([{ ...openGroup(), isClosing: true }, waitingGroup()]);
  const [target, stop, entry] = rows;

  expect([target, stop].map(obstacleOf)).toEqual(["The position is being closed.", "The position is being closed."]);
  expect([target?.grip, stop?.grip]).toEqual([null, null]);
  expect(entry).toMatchObject({ name: "Buy stop 1", grip });
  expect(obstacleOf(entry)).toBe("");
});

test("the target that closes the position promises no loss: it goes through the market and is filled there", () => {
  const [target, stop] = openGroup().legs;
  if (target === undefined || stop === undefined) throw new Error("no such orders");
  const legs = [{ ...target, asked: 27600, status: "changing" as const }, stop];

  const rows = rowsOf([{ ...openGroup(), isClosing: true, legs }]);

  expect(rows.map(({ name, amount }) => [name, amount])).toEqual([["Target 2", "closing"], ["Stop 2", "−$47.50"]]);
});

test("an order without a price has no line", () => {
  expect(rowsOf([group("a", [leg(1, "exit", null, { type: "MKT" })])])).toEqual([]);
});

test("the key cancels the line and cannot be pressed when that is under way", () => {
  const cancel = vi.fn();

  const [key] = only({}, { cancel }).keys;
  key?.press();

  expect(key).toMatchObject({ look: "close", title: "Cancel Stop 2", obstacle: "" });
  expect(cancel).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ orderIds: [1] }));
  expect(obstacleOf(only({}, { isBusy: () => true }))).toBe("Waiting for the server.");
  expect(obstacleOf(only({ status: "cancelling" }))).toBe("It is being cancelled already.");
  expect(obstacleOf(only({ status: "unknown" }))).toBe("It is not known what became of this order.");
});

test("what the server notes about an order is the hint of its chip", () => {
  expect(only({ note: "outside of the price limits" }).hint).toBe("outside of the price limits");
});

const held = (values: Partial<Held> = {}): Held => ({ key: "stop-1", orderIds: [1], price: 27620, ...values });

test("the line in the hand shows the price and the result under the pointer", () => {
  const row = only({}, { held: held() });

  expect(row).toMatchObject({ key: "stop-1", state: "hand", price: 27620, isPriceShown: true, amount: "−$32.50" });
  expect(lineTexts(row)).toEqual(["27614 solid full full", "27620 dashed thin hollow"]);
});

test("the line in the hand turns red where it may not be dropped", () => {
  expect(only({}, { held: held(), objection: "The stop must stay below the market." })).toMatchObject({
    state: "wrong",
    hint: "The stop must stay below the market.",
  });
});

test("a line in the hand is not disturbed by a wish or a new price of the server", () => {
  const row = only({ price: 27616, asked: 27618, status: "changing" }, { held: held(), wishes: new Map([[1, 27630]]) });

  expect(lineTexts(row)).toEqual(["27616 solid full full", "27620 dashed thin hollow"]);
});

test("lines that are split while one is in the hand stay one under the finger", () => {
  const groups = [group("a", [leg(1, "stop", 27614)]), group("b", [leg(2, "stop", 27618)])];

  const rows = rowsOf(groups, { held: held({ orderIds: [1, 2] }) });

  expect(rows).toHaveLength(1);
  expect(rows[0]).toMatchObject({ key: "stop-1", name: "Stop 2" });
  expect(rows[0]?.strokes.map((stroke) => stroke.price)).toEqual([27614, 27618, 27620]);
});

test("a line of several trades cannot be moved while one of them is being closed, also when it is in the hand", () => {
  const groups = [group("a", [leg(1, "stop", 27614)]), group("b", [leg(2, "stop", 27618)], { isClosing: true })];

  const rows = rowsOf(groups, { held: held({ orderIds: [1, 2] }) });

  expect(rows.map((row) => [row.grip, obstacleOf(row)])).toEqual([[null, "The position is being closed."]]);
});

test("a part that falls out of the hand has a row and a key of its own", () => {
  // The first trade is over: its stop, which the server was trailing, is being cancelled.
  const ending = group("a", [leg(1, "stop", 27614, { asked: 27618, status: "cancelling" })]);

  const rows = rowsOf([ending, group("b", [leg(2, "stop", 27614)])], { held: held({ orderIds: [1, 2] }) });

  expect(rows.map(({ name, state }) => [name, state])).toEqual([["Stop 1", "pending"], ["Stop 1", "hand"]]);
  expect(rows[1]?.key).toBe("stop-1");
  expect(rows[0]?.key).not.toBe("stop-1");
});

test("a line that is joined with another one while it is in the hand keeps its place in the page", () => {
  const groups = [group("a", [leg(1, "stop", 27614)]), group("b", [leg(2, "stop", 27614)])];

  const rows = rowsOf(groups, { held: held({ key: "stop-2", orderIds: [2] }) });

  expect(rows.map((row) => [row.key, row.name])).toEqual([["stop-2", "Stop 2"]]);
});

test("the other lines do not notice that one is in the hand", () => {
  const groups = [openGroup()];
  const others = (rows: readonly Row[]): readonly Row[] => rows.filter((row) => row.tone === "target");

  const [before] = others(rowsOf(groups));
  const [after] = others(rowsOf(groups, { held: held({ key: "stop-12", orderIds: [12] }) }));

  expect(JSON.stringify(after)).toBe(JSON.stringify(before));
});

test("the line in the hand is gone when its orders have ended or are ending", () => {
  const lines = (values: Partial<Leg>): readonly OrderLine[] => orderLines([group("a", [leg(1, "stop", 27614, values)])], CONTRACT.id);

  expect(inHand(lines({}), held())?.orderIds).toEqual([1]);
  expect(inHand(lines({ status: "cancelling" }), held())).toBeNull();
  expect(inHand(lines({}), held({ orderIds: [9] }))).toBeNull();
  expect(inHand(lines({}), null)).toBeNull();
});
