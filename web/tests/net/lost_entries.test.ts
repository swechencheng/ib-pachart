// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { lostEntries } from "../../src/net/lost_entries.ts";
import type { Armed, Fill, Group } from "../../src/protocol.ts";
import * as says from "./server_says.ts";

const BAR = 3000;

const armed = (change: Partial<Armed> = {}): Armed => ({
  id: "a1",
  symbol: "MES",
  side: 1,
  quantity: 1,
  bar: BAR,
  rule: { mode: "swing", ticks: 20, r: 2 },
  reverse: false,
  ...change,
});

const group = (change: Partial<Group> = {}): Group => ({
  id: "g1",
  symbol: "MES",
  contractId: 11,
  side: 1,
  quantity: 1,
  open: 0,
  created: BAR + 301,
  trail: "off",
  isClosing: false,
  isShrinking: false,
  legs: [],
  ...change,
});

const fill = (change: Partial<Fill> = {}): Fill => ({
  id: "f1",
  symbol: "MES",
  contractId: 11,
  time: BAR + 320,
  side: 1,
  quantity: 1,
  price: 27_600,
  role: "entry",
  ...change,
});

test("armed entries that are nowhere any more are lost", () => {
  const before = says.trade({ armed: [armed(), armed({ id: "a2", side: -1 })] });

  expect(lostEntries(before, says.trade())).toBe(2);
});

test("a server that still has armed entries was not restarted, somebody has taken the missing one back", () => {
  const before = says.trade({ armed: [armed(), armed({ id: "a2" })] });

  expect(lostEntries(before, says.trade({ armed: [armed()] }))).toBe(0);
});

test("the account that is in the background now looks after its entries itself", () => {
  const before = says.trade({ account: "real", armed: [armed()] });

  expect(lostEntries(before, says.trade({ other: { account: "real", text: "1 order", isBad: false } }))).toBe(0);
  expect(lostEntries(before, says.trade())).toBe(1);
});

test.each([
  ["an order", { groups: [group()] }],
  ["a trade", { fills: [fill()] }],
])("an entry that has become %s meanwhile is not lost", (_what, now) => {
  const before = says.trade({ armed: [armed()] });

  expect(lostEntries(before, says.trade(now))).toBe(0);
});

test.each([
  ["of the other side", { groups: [group({ side: -1 })], fills: [fill({ side: -1 })] }],
  ["of another symbol", { groups: [group({ symbol: "NQ" })], fills: [fill({ symbol: "NQ" })] }],
  ["from before the end of the bar", { groups: [group({ created: BAR + 60 })], fills: [fill({ time: BAR + 60 })] }],
  ["that closed something", { fills: [fill({ role: "target" })] }],
])("orders and trades %s have nothing to do with it", (_what, now) => {
  const before = says.trade({ armed: [armed()] });

  expect(lostEntries(before, says.trade(now))).toBe(1);
});

test("a page that knew of no entry misses none", () => {
  expect(lostEntries(null, says.trade())).toBe(0);
  expect(lostEntries(says.trade(), says.trade())).toBe(0);
});
