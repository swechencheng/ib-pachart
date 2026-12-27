import { readFileSync } from "node:fs";
import { describe, expect, test } from "vitest";
import { riskOfSetup, type SetupFacts, setupOf } from "../../src/panel/setups.ts";
import type { ExitRule, Side, Signal } from "../../src/protocol.ts";
import { PAD } from "../fake_page.ts";
import { group, leg, openGroup, waitingGroup } from "../orders/build.ts";

/** Flat; the last bar goes from 27632 to 27647, the running one is a little higher. The last trade was at the bid. */
const facts = (values: Partial<SetupFacts> = {}): SetupFacts => ({
  pad: { ...PAD, close: { time: 3300, buy: [27651, 27635, 27683], sell: [27635, 27651, 27603] } },
  last: 27640,
  bid: 27640,
  ask: 27641,
  price: null,
  rule: { mode: "bar", ticks: 20, r: 2 },
  intent: "open",
  open: [],
  ...values,
});

test("the signal pad has its prices from the server", () => {
  expect(setupOf("now", 1, facts())).toEqual({ entry: 27648, stop: 27631, target: 27682 });
  expect(setupOf("now", -1, facts())).toEqual({ entry: 27631, stop: 27648, target: 27597 });
  expect(setupOf("close", 1, facts())).toEqual({ entry: 27651, stop: 27635, target: 27683 });
});

test("without the bar behind it, without a quote or a price there is no setup", () => {
  expect(setupOf("now", 1, facts({ pad: null }))).toBeNull();
  expect(setupOf("close", 1, facts({ pad: { ...PAD, close: null } }))).toBeNull();
  expect(setupOf("market", 1, facts({ ask: null }))).toBeNull();
  expect(setupOf("market", -1, facts({ bid: null }))).toBeNull();
  expect(setupOf("limit", 1, facts())).toBeNull();
});

test("at market: in at the other side of the quote; the desk reckons the exits from the last price", () => {
  expect(setupOf("market", 1, facts())).toEqual({ entry: 27641, stop: 27631, target: 27640 + 2 * 9 });
  expect(setupOf("market", -1, facts())).toEqual({ entry: 27640, stop: 27651, target: 27640 - 2 * 11 });
});

test("at market before the first trade: the quote has to do", () => {
  expect(setupOf("market", 1, facts({ last: null }))).toEqual({ entry: 27641, stop: 27631, target: 27641 + 2 * 10 });
});

test("at a price of the trader the exits follow the same rule", () => {
  expect(setupOf("limit", 1, facts({ price: 27639 }))).toEqual({ entry: 27639, stop: 27631, target: 27655 });
  expect(setupOf("stop", 1, facts({ price: 27655 }))).toEqual({ entry: 27655, stop: 27631, target: 27703 });
});

test("a structure on the wrong side of the price cannot be a stop: the fixed distance is taken", () => {
  expect(setupOf("limit", 1, facts({ price: 27620 }))).toEqual({ entry: 27620, stop: 27600, target: 27660 });
  expect(setupOf("limit", 1, facts({ price: 27631 }))?.stop).toBe(27611);
  expect(setupOf("limit", -1, facts({ price: 27660 }))?.stop).toBe(27680);
});

interface Scene {
  readonly market: string;
  readonly rule: ExitRule;
  readonly signal: Signal | null;
  readonly entries: readonly { what: string; side: Side; price: number; stop: number; target: number | null }[];
}

/** The server is tested with the same table: what the page shows before the click is what is sent. */
const CASES = new URL("../../../tests/exit_cases.json", import.meta.url);
const table: { readonly scenes: readonly Scene[] } = JSON.parse(readFileSync(CASES, "utf8"));

describe.each(table.scenes)("$market, $rule.mode $rule.ticks", ({ rule, signal, entries }) => {
  test.each(entries)("$what", ({ side, price, stop, target }) => {
    const atPrice = facts({ pad: signal, rule, price });
    const atMarket = facts({ pad: signal, rule, last: price, bid: price, ask: price });

    expect(setupOf("limit", side, atPrice)).toEqual({ entry: price, stop, target });
    expect(setupOf("stop", side, atPrice)).toEqual({ entry: price, stop, target });
    expect(setupOf("market", side, atMarket)).toEqual({ entry: price, stop, target });
  });
});

test("with a fixed distance the bars do not matter", () => {
  const rule = { mode: "ticks", ticks: 12, r: 1 } as const;

  expect(setupOf("market", 1, facts({ rule }))).toEqual({ entry: 27641, stop: 27628, target: 27652 });
  expect(setupOf("market", -1, facts({ rule, pad: null }))).toEqual({ entry: 27640, stop: 27652, target: 27628 });
});

test("the target is rounded towards the entry and at least one tick away; without one there is none", () => {
  const at = (r: number, ticks: number): number | null | undefined =>
    setupOf("limit", 1, facts({ price: 27630, rule: { mode: "ticks", ticks, r } }))?.target;

  expect(at(1.5, 5)).toBe(27630 + 7);
  expect(at(0.1, 5)).toBe(27630 + 1);
  expect(at(0, 5)).toBeNull();
});

test("an exit has no exits of its own", () => {
  expect(setupOf("now", -1, facts({ intent: "exit" }))).toEqual({ entry: 27631, stop: null, target: null });
});

test("what is added starts with the tightest stop and the nearest target of the position", () => {
  const open = [
    openGroup("a", 1),
    group("b", [leg(21, "target", 27665), leg(22, "stop", 27625)]),
    waitingGroup("c", 31), // not part of the position yet
  ];

  expect(setupOf("now", 1, facts({ intent: "add", open }))).toEqual({ entry: 27648, stop: 27625, target: 27665 });
  expect(setupOf("market", 1, facts({ intent: "add", open }))).toEqual({ entry: 27641, stop: 27625, target: 27665 });
});

test("the same for a short position", () => {
  const short = group("s", [leg(1, "target", 27600, { side: 1 }), leg(2, "stop", 27655, { side: 1 })], { side: -1 });
  const tighter = group("t", [leg(3, "target", 27610, { side: 1 }), leg(4, "stop", 27650, { side: 1 })], { side: -1 });

  const setup = setupOf("now", -1, facts({ intent: "add", open: [short, tighter] }));

  expect(setup).toEqual({ entry: 27631, stop: 27650, target: 27610 });
});

test("an exit that is on its way to another price counts there", () => {
  const moving = group("a", [leg(1, "target", 27671, { asked: 27668 }), leg(2, "stop", 27614, { asked: 27626 })]);

  expect(setupOf("now", 1, facts({ intent: "add", open: [moving] }))).toEqual({ entry: 27648, stop: 27626, target: 27668 });
});

test.each([
  ["neither a stop nor a target: both come from the rule", [], { stop: 27631, target: 27682 }],
  ["no stop: it comes from the rule", [leg(1, "target", 27671)], { stop: 27631, target: 27671 }],
  ["no target: none is added", [leg(2, "stop", 27614)], { stop: 27614, target: null }],
])("what is added to a position with %s", (_, legs, exits) => {
  expect(setupOf("now", 1, facts({ intent: "add", open: [group("a", legs)] }))).toEqual({ entry: 27648, ...exits });
});

test("the risk in dollars, only where a stop limits it", () => {
  expect(riskOfSetup({ entry: 27648, stop: 27631, target: null }, 1, 2, 1.25)).toBe(42.5);
  expect(riskOfSetup({ entry: 27648, stop: null, target: null }, 1, 2, 1.25)).toBeNull();
  expect(riskOfSetup({ entry: 27620, stop: 27631, target: null }, 1, 1, 1.25)).toBeNull();
  expect(riskOfSetup({ entry: 27620, stop: 27620, target: null }, 1, 1, 1.25)).toBeNull();
});
