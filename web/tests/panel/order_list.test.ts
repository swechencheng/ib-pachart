import { expect, test } from "vitest";
import { listed, stateWords } from "../../src/panel/order_list.ts";
import type { Leg } from "../../src/protocol.ts";
import { type OrderLine, orderLines } from "../../src/trade/lines.ts";
import { CONTRACT } from "../fake_page.ts";
import { group, leg, openGroup, waitingGroup } from "../orders/build.ts";

const lineWith = (values: Partial<Leg>): OrderLine => {
  const [line] = orderLines([group("a", [leg(1, "stop", 27614, values)])], CONTRACT.id);
  if (line === undefined) throw new Error("no line");
  return line;
};

test("what waits to get in comes first, then the ways out", () => {
  const closing = group("c", [leg(31, "exit", null, { type: "MKT" })]);

  const lines = listed(orderLines([openGroup(), closing, waitingGroup()], CONTRACT.id));

  expect(lines.map(({ role, status }) => `${role} ${status}`)).toEqual([
    "entry working",
    "stop working",
    "stop held",
    "target working",
    "target held",
    "exit working",
  ]);
});

test("no row changes its place when an entry is filled and its exits begin to work", () => {
  const filled = openGroup("w", 1, 1);
  const keysOf = (groups: Parameters<typeof orderLines>[0]): readonly string[] => listed(orderLines(groups, CONTRACT.id)).map(({ key }) => key);
  const before = keysOf([openGroup(), waitingGroup()]);
  const after = keysOf([openGroup(), { ...filled, legs: waitingGroup().legs.slice(1).map((item) => ({ ...item, status: "working" as const })) }]);

  expect(before).toEqual(["entry-1", "stop-12", "stop-3", "target-11", "target-2"]);
  expect(after).toEqual(before.slice(1));
});

test("orders of one kind stay in the order of the server", () => {
  const lines = listed(orderLines([openGroup("a", 11), group("b", [leg(5, "stop", 27600)])], CONTRACT.id));

  expect(lines.map(({ key }) => key)).toEqual(["stop-12", "stop-5", "target-11"]);
});

test.each<[Partial<Leg>, string]>([
  [{ status: "working" }, ""],
  [{ status: "sending" }, "sending"],
  [{ status: "pending" }, "not at the exchange yet"],
  [{ status: "changing", asked: 27620 }, "changing"],
  [{ status: "held" }, "waits for the entry"],
  [{ status: "held", asked: 27620 }, "changing"],
  [{ status: "cancelling", asked: 27620 }, "cancelling"],
  [{ status: "unknown" }, "outcome unknown"],
])("an order with %o says: %s", (values, words) => {
  expect(stateWords(lineWith(values), false)).toBe(words);
});

test("a price that was just typed counts as a change before the server says so", () => {
  expect(stateWords(lineWith({}), true)).toBe("changing");
  expect(stateWords(lineWith({ status: "unknown" }), true)).toBe("outcome unknown");
});
