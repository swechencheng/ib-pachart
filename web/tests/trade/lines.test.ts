import { expect, test } from "vitest";
import type { Group, Leg } from "../../src/protocol.ts";
import { lineName, orderLines, resultAt } from "../../src/trade/lines.ts";

const leg = (orderId: number, values: Partial<Leg>): Leg => ({
  orderId,
  role: "stop",
  side: -1,
  type: "STP",
  quantity: 1,
  filled: 0,
  price: 100,
  asked: null,
  status: "working",
  note: "",
  ...values,
});

const group = (id: string, legs: readonly Leg[], contractId = 7): Group => ({
  id,
  symbol: "MES",
  contractId,
  side: 1,
  quantity: 1,
  open: 1,
  created: 0,
  trail: "off",
  isClosing: false,
  isShrinking: false,
  legs,
});

test("stops of two groups at one price are one line", () => {
  const lines = orderLines([group("a", [leg(1, { quantity: 2, filled: 1 })]), group("b", [leg(2, { quantity: 3, filled: 1 })])], 7);

  expect(lines).toHaveLength(1);
  expect(lines[0]).toMatchObject({ key: "stop-1", orderIds: [1, 2], groupIds: ["a", "b"], quantity: 3, price: 100 });
});

test("a stop that is being moved leaves the line of the others", () => {
  const lines = orderLines([group("a", [leg(1, { asked: 104 })]), group("b", [leg(2, {})])], 7);

  expect(lines.map((line) => line.orderIds)).toEqual([[1], [2]]);
});

test.each([
  ["waits for its entry", "held"],
  ["is not at the exchange yet", "pending"],
  ["is being cancelled", "cancelling"],
  ["has an unknown outcome", "unknown"],
] as const)("an order that %s is not mixed with one that works", (_, status) => {
  const lines = orderLines([group("a", [leg(1, { status })]), group("b", [leg(2, {})])], 7);

  expect(lines.map((line) => [line.orderIds, line.status])).toEqual([
    [[1], status],
    [[2], "working"],
  ]);
});

test.each([
  ["nothing is open yet", { open: 0 }, [false, true, true]],
  ["a part of it is open", { open: 1 }, [false, false, false]],
])("exits wait for their entry while %s, also when they are being changed", (_, values, isWaiting) => {
  const entry = leg(1, { role: "entry", side: 1, price: 110 });
  const exits = [leg(2, { status: "held", role: "target", price: 120 }), leg(3, { status: "changing", asked: 104 })];

  const lines = orderLines([{ ...group("a", [entry, ...exits]), ...values }], 7);

  expect(lines.map((line) => line.isWaiting)).toEqual(isWaiting);
});

test("exits know the price of their entry order, other contracts are left out", () => {
  const entry = leg(1, { role: "entry", side: 1, price: 110 });
  const lines = orderLines([group("a", [entry, leg(2, { status: "held" })]), group("b", [leg(3, {})], 8)], 7);

  expect(lines.map((line) => [line.role, line.entry])).toEqual([
    ["entry", null],
    ["stop", 110],
  ]);
});

test("the result of a short position grows when the price falls", () => {
  expect(resultAt({ quantity: -2, average: 100.5 }, 98, 1.25)).toBe(6.25);
});

test.each([
  [{ role: "entry", side: 1, type: "STP" }, "Buy stop"],
  [{ role: "entry", side: -1, type: "LMT" }, "Sell limit"],
  [{ role: "stop", side: -1, type: "STP" }, "Stop"],
  [{ role: "target", side: -1, type: "LMT" }, "Target"],
  [{ role: "exit", side: -1, type: "MKT" }, "Sell to close"],
] as const)("%j is called %s", (line, name) => {
  expect(lineName(line)).toBe(name);
});
