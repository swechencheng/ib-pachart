import { describe, expect, test } from "vitest";
import type { Group, Leg, Role, Side } from "../../src/protocol.ts";
import {
  exitsObjection,
  limitObjection,
  opposedObjection,
  type Plan,
  reversalObjection,
  sizeObjection,
  targetObjection,
  wayObjection,
} from "../../src/trade/entry_objection.ts";

const leg = (role: Role, price: number | null, values: Partial<Leg> = {}): Leg => ({
  orderId: 1,
  role,
  side: -1,
  type: role === "target" ? "LMT" : "STP",
  quantity: 1,
  filled: 0,
  price,
  asked: null,
  status: "working",
  note: "",
  ...values,
});

const trade = (legs: readonly Leg[], values: Partial<Group> = {}): Group => ({
  id: "a",
  symbol: "MES",
  contractId: 7,
  side: 1,
  quantity: 1,
  open: 1,
  created: 0,
  trail: "off",
  isClosing: false,
  isShrinking: false,
  legs,
  ...values,
});

const plan = (intent: Plan["intent"], side: Side, price = 100, quantity = 1): Plan => ({ intent, side, price, quantity });
const waiting = (side: Side, price: number, values: Partial<Leg> = {}): Group =>
  trade([leg("entry", price, { side, ...values })], { side, open: 0 });

test("no third trade beside two that are open against each other, but every way out", () => {
  const why = "Two opposite trades are open. Close them first.";
  const groups = [trade([]), trade([], { side: -1 })];

  expect([opposedObjection(plan("open", 1), groups), opposedObjection(plan("open", -1), groups)]).toEqual([why, why]);
  expect(opposedObjection(plan("exit", -1), groups)).toBe("");
  expect(opposedObjection(plan("add", 1), [trade([]), waiting(-1, 90)])).toBe("");
});

test("a stop entry needs half of the way to its target", () => {
  const why = (last: number | null, target: number | null, side: Side = 1): string => wayObjection(plan("open", side, 100), last, target, String);
  const late = "Half of the way to the target 112 is gone.";

  expect([why(99, 112), why(106, 112), why(107, 112), why(112, 112), why(114, 112)]).toEqual(["", "", late, late, late]);
  expect([why(94, 88, -1), why(93, 88, -1)]).toEqual(["", "Half of the way to the target 88 is gone."]);
  expect([why(114, null), why(null, 112)]).toEqual(["", ""]);
});

test("a limit against the position is the target of the trades that have none", () => {
  const why = (groups: readonly Group[], price = 120, quote: number | null = 100): string =>
    targetObjection(plan("target", -1, price), groups, quote);
  const [bare, whole] = [trade([leg("stop", 90)]), trade([leg("stop", 90), leg("target", 130)])];

  expect([why([bare]), why([bare, whole]), why([bare], 120, null)]).toEqual(["", "", ""]);
  expect(why([whole])).toBe("To take profit there, move the target.");
  expect([why([bare], 101), why([bare], 100), why([bare], 99)]).toEqual(["", ...Array(2).fill("To get out now, use Close.")]);
  expect(why([bare, waiting(1, 110)])).toBe(""); // an add that waits is no part of the position yet
  expect(why([bare, trade([])])).toBe("There is no stop. Use Protect now first.");
  expect(why([trade([leg("stop", 90), leg("entry", 110, { quantity: 2, filled: 1 })])])).toBe("Its entry still waits for the rest.");
  expect(why([bare, trade([leg("stop", 90, { status: "unknown" })])])).toBe("It is not known what became of an order.");
});

describe("the exits of the position", () => {
  const why = (what: Plan, groups: readonly Group[]): string => exitsObjection(what, groups, String);
  const long = [trade([leg("stop", 90), leg("target", 120)])];
  const short = [trade([leg("stop", 110, { side: 1 }), leg("target", 80, { side: 1 })], { side: -1 })];

  test.each([
    [90, "The stop at 90 comes first."],
    [91, ""],
    [119, ""],
    [120, "The target at 120 comes first."],
  ])("more of a long position gets in between its stop and its target: %i", (price, sentence) => {
    expect(why(plan("add", 1, price), long)).toBe(sentence);
  });

  test.each([
    [110, "The stop at 110 comes first."],
    [109, ""],
    [81, ""],
    [80, "The target at 80 comes first."],
  ])("of a short one as well: %i", (price, sentence) => {
    expect(why(plan("add", -1, price), short)).toBe(sentence);
  });

  test("of several exits the one that the market reaches first counts", () => {
    const both = [...long, trade([leg("stop", 95), leg("target", 110)])];

    expect(why(plan("add", 1, 94), both)).toBe("The stop at 95 comes first.");
    expect(why(plan("add", 1, 111), both)).toBe("The target at 110 comes first.");
    expect(why(plan("reverse", -1, 94), both)).toBe("The stop at 95 comes first.");
  });

  test("a position is turned around at its stop or before it, never behind it", () => {
    expect([91, 90, 89].map((price) => why(plan("reverse", -1, price), long))).toEqual(["", "", "The stop at 90 comes first."]);
    expect([109, 110, 111].map((price) => why(plan("reverse", 1, price), short))).toEqual(["", "", "The stop at 110 comes first."]);
  });

  test("a stop that would end it does nothing where the stops are already, or nearer", () => {
    const both = [...long, trade([leg("stop", 95)])];

    expect([91, 90, 89].map((price) => why(plan("exit", -1, price), both))).toEqual(["", "The stop is already at 90.", "The stop is already at 90."]);
    expect([109, 110].map((price) => why(plan("exit", 1, price), short))).toEqual(["", "The stop is already at 110."]);
  });

  test("contracts without a stop can get one anywhere", () => {
    expect(why(plan("exit", -1, 80), [...long, trade([])])).toBe("");
    expect(why(plan("exit", -1, 80), [])).toBe("");
  });

  test("the price that an exit is on its way to counts", () => {
    expect(why(plan("add", 1, 93), [trade([leg("stop", 90, { asked: 95 })])])).toBe("The stop at 95 comes first.");
  });

  test.each(["cancelling", "unknown"] as const)("an exit that may not take effect stands in no way: %s", (status) => {
    expect(why(plan("add", 1, 80), [trade([leg("stop", 90, { status })])])).toBe("");
  });

  test.each(["held", "pending"] as const)("an exit that is going to work counts as it does on the desk: %s", (status) => {
    expect(why(plan("add", 1, 80), [trade([leg("stop", 90, { status })])])).toBe("The stop at 90 comes first.");
  });

  test("the exits of an entry that waits are none of the position", () => {
    const groups = [...long, trade([leg("stop", 95, { status: "changing" })], { open: 0 }), waiting(1, 105)];

    expect(why(plan("add", 1, 93), groups)).toBe("");
    expect(why(plan("exit", -1, 90), groups)).toBe("The stop is already at 90.");
  });
});

describe("a position with an order that the broker has lost", () => {
  const lost = trade([leg("stop", 90, { status: "unknown" }), leg("target", 120)]);
  const why = "It is not known what became of an order.";
  const exitAt = (price: number, groups: readonly Group[]): string => exitsObjection(plan("exit", -1, price), groups, String);

  test("is neither turned around nor given another stop before that is settled", () => {
    expect(reversalObjection(plan("reverse", -1), [lost])).toBe(why);
    expect(exitAt(95, [lost])).toBe(why);
  });

  test("has other trades, whose stops can be moved", () => {
    const other = trade([leg("stop", 90)]);

    expect([exitAt(91, [lost, other]), exitAt(90, [lost, other])]).toEqual(["", why]);
    expect(exitAt(90, [lost, trade([])])).toBe("");
  });

  test("a lost entry is none of its orders", () => {
    const groups = [trade([leg("stop", 90)]), waiting(1, 105, { status: "unknown" })];

    expect(reversalObjection(plan("reverse", -1), groups)).toBe("");
    expect(exitAt(90, groups)).toBe("The stop is already at 90.");
  });
});

test("a limit may lie some ticks beyond the quote, not more", () => {
  const why = (side: Side, quote: number | null): string => limitObjection(plan("open", side), quote, 4, String);

  expect([why(1, 96), why(1, 95)]).toEqual(["", "The limit lies 5 beyond the market."]);
  expect([why(-1, 104), why(-1, 105)]).toEqual(["", "The limit lies 5 beyond the market."]);
  expect([why(1, 120), why(1, null)]).toEqual(["", ""]);
});

describe("the size", () => {
  test("what is open and what is ordered on this side count together", () => {
    const groups = [trade([], { open: 2 }), waiting(1, 105, { quantity: 3, filled: 1 }), waiting(-1, 95, { quantity: 5 })];

    expect(sizeObjection(plan("add", 1), "MES", groups, 5)).toBe("");
    expect(sizeObjection(plan("add", 1, 100, 2), "MES", groups, 5)).toBe("That would be 6 contracts, the limit is 5.");
    expect(sizeObjection(plan("reverse", -1), "MES", groups, 5)).toBe("That would be 6 contracts, the limit is 5.");
  });

  test("the larger side of every other symbol counts too", () => {
    const other = (side: Side, open: number): Group => trade([], { symbol: "MNQ", side, open });
    const groups = [trade([], { open: 2 }), other(1, 2), other(-1, 1)];

    expect(sizeObjection(plan("add", 1), "MES", groups, 5)).toBe("");
    expect(sizeObjection(plan("add", 1, 100, 2), "MES", groups, 5)).toBe("6 contracts in all symbols, the limit is 5.");
    expect(sizeObjection(plan("reverse", -1, 100, 3), "MES", groups, 5)).toBe("");
    expect(sizeObjection(plan("open", -1, 100, 2), "MNQ", groups, 5)).toBe("");
  });

  test("the larger side counts also when it is the short one, or not the one of the new order", () => {
    const groups = [waiting(-1, 90, { quantity: 4 }), trade([], { symbol: "MNQ", side: -1 })];

    expect(sizeObjection(plan("open", 1, 100, 4), "MES", groups, 5)).toBe("");
    expect(sizeObjection(plan("open", 1), "MES", [...groups, trade([], { symbol: "ES", side: -1 })], 5)).not.toBe("");
  });

  test("never bars the way out", () => {
    expect(sizeObjection(plan("exit", -1), "MES", [waiting(-1, 95, { quantity: 5 })], 5)).toBe("");
  });
});

describe("a reversal", () => {
  const long = trade([leg("stop", 90)]);
  const why = (intent: Plan["intent"], groups: readonly Group[]): string => reversalObjection(plan(intent, -1), groups);

  test("waits where the last stop of the position is, and there is only one", () => {
    const sooner = trade([leg("stop", 95)]);

    expect(why("reverse", [long, sooner, waiting(-1, 90)])).toBe("A reversal is already waiting.");
    expect(why("reverse", [long, sooner, waiting(-1, 80, { asked: 90 })])).toBe("A reversal is already waiting.");
  });

  test("an entry that waits elsewhere or in the direction of the position is none", () => {
    expect(why("reverse", [long, waiting(-1, 89), waiting(1, 90)])).toBe("");
  });

  test("is in the way of nothing else", () => {
    expect(why("exit", [long, waiting(-1, 90)])).toBe("");
  });
});

test("every reason fits into its line of the panel, a tablet shows nobody what is cut off", () => {
  const LINE = 48;
  const textOf = (): string => "25401.25";
  const long = [trade([leg("stop", 90), leg("target", 120)])];
  const opposed = [trade([]), trade([], { side: -1 })];
  const elsewhere = [trade([], { symbol: "MNQ", open: 10 })];
  const reasons = [
    opposedObjection(plan("open", 1), opposed),
    sizeObjection(plan("open", 1), "MES", [trade([], { open: 10 })], 10),
    sizeObjection(plan("open", 1), "MES", elsewhere, 10),
    reversalObjection(plan("reverse", -1), [trade([leg("stop", 90)]), waiting(-1, 90)]),
    reversalObjection(plan("reverse", -1), [trade([leg("stop", 90, { status: "unknown" })])]),
    limitObjection(plan("open", 1), 80, 4, textOf),
    wayObjection(plan("open", 1), 112, 112, textOf),
    exitsObjection(plan("add", 1, 80), long, textOf),
    exitsObjection(plan("add", 1, 120), long, textOf),
    exitsObjection(plan("exit", -1, 90), long, textOf),
  ];

  expect(reasons.filter((reason) => reason === "" || reason.length > LINE)).toEqual([]);
});
