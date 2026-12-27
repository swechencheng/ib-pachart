import { expect, test } from "vitest";
import { amountAt, bracketsOf } from "../../src/orders/worth.ts";
import type { Group } from "../../src/protocol.ts";
import { positionOf } from "../fake_page.ts";
import { group, leg, lineOf, openGroup, waitingGroup } from "./build.ts";

const TICK_VALUE = 1.25;

test("an exit says what it would bring for the open position", () => {
  const facts = { groups: [openGroup()], position: positionOf(2, 27633), tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "stop"), 27614, facts)).toBe("−$47.50");
  expect(amountAt(lineOf(facts.groups, "target"), 27671, facts)).toBe("+$95.00");
  expect(amountAt(lineOf(facts.groups, "stop"), 27633, facts)).toBe("$0.00");
});

test("the exit of a short position gains when it buys lower", () => {
  const cover = leg(5, "target", 27600, { side: 1, quantity: 3 });
  const facts = { groups: [group("s", [cover], { side: -1 })], position: positionOf(-3, 27610), tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "target"), 27600, facts)).toBe("+$37.50");
});

test("an exit that waits is measured from its entry order, not from the position", () => {
  const facts = { groups: [waitingGroup()], position: positionOf(2, 27000), tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "stop"), 27631, facts)).toBe("−$21.25");
});

test("exits of several entries that wait at one price each count from their own entry, where it is going to be", () => {
  const nearer = group("n", [leg(5, "entry", 27638, { asked: 27640, status: "changing" }), leg(6, "stop", 27631, { status: "held" })], { open: 0 });
  const facts = { groups: [waitingGroup(), nearer], position: positionOf(2, 27000), tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "stop"), 27631, facts)).toBe("−$32.50");
});

test("an exit that waits is still measured from its entry while it is being changed", () => {
  const [entry, , stop] = waitingGroup().legs;
  if (entry === undefined || stop === undefined) throw new Error("no such orders");
  const moved = { ...waitingGroup(), legs: [entry, { ...stop, asked: 27638, status: "changing" as const }] };
  const facts = { groups: [moved], position: positionOf(2, 27000), tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "stop"), 27638, facts)).toBe("−$12.50");
});

test("the target of a breakout pair goes along with its entry; one that the trader has moved limits it", () => {
  const side = (id: number, values: Parameters<typeof group>[2], ...[entry, stop, target]: readonly number[]): Group =>
    group(`p${id}`, [leg(id, "entry", entry ?? null), leg(id + 1, "stop", stop ?? null), leg(id + 2, "target", target ?? null)], { open: 0, ...values });
  const lower = side(21, { side: -1 }, 27600, 27630, 27570);
  const targetOf = (upper: Group, others: readonly Group[]): number | null | undefined =>
    bracketsOf(lineOf([upper], "entry"), [upper, ...others])[0]?.target;

  expect(targetOf(side(11, {}, 27630, 27600, 27660), [lower])).toBeNull();
  expect(targetOf(side(11, {}, 27630, 27600, 27670), [lower])).toBe(27670);
  expect(targetOf(side(11, {}, 27630, 27600, 27660), [])).toBe(27660);
  expect(targetOf(side(11, {}, 27630, 27600, 27660), [{ ...lower, open: 1 }])).toBe(27660);
});

test("nothing is said about an exit that waits for an entry at the market", () => {
  const atOnce = group("m", [leg(1, "entry", null, { type: "MKT" }), leg(2, "stop", 27631, { status: "held" })], { open: 0 });
  const facts = { groups: [atOnce], position: positionOf(2, 27000), tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "stop"), 27631, facts)).toBe("");
});

test("a working exit whose entry is still partly open is measured from the position", () => {
  const partly = group("p", [
    leg(1, "entry", 27648, { quantity: 2, filled: 1 }),
    leg(2, "stop", 27631, { quantity: 1 }),
  ]);
  const facts = { groups: [partly], position: positionOf(1, 27649), tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "stop"), 27631, facts)).toBe("−$22.50");
});

test("an entry says what it risks at the price where it is shown", () => {
  const facts = { groups: [waitingGroup("w", 1, 2)], position: null, tickValue: TICK_VALUE };
  const entry = lineOf(facts.groups, "entry");

  expect(amountAt(entry, 27648, facts)).toBe("risk $42.50");
  expect(amountAt(entry, 27650, facts)).toBe("risk $47.50");
});

test("the risk of entries on one line is the sum of their own risks", () => {
  const far = group("b", [leg(7, "entry", 27648), leg(8, "stop", 27608, { status: "held" })]);
  const facts = { groups: [waitingGroup(), far], position: null, tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "entry"), 27648, facts)).toBe("risk $71.25");
});

test("only what is still to be filled is at risk", () => {
  const partly = group("p", [leg(1, "entry", 27648, { quantity: 3, filled: 2 }), leg(2, "stop", 27640)]);
  const facts = { groups: [partly], position: null, tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "entry"), 27648, facts)).toBe("risk $10.00");
});

test("a wished stop counts for the risk before the broker has confirmed it", () => {
  const moved = group("m", [leg(1, "entry", 27648), leg(2, "stop", 27631, { asked: 27640, status: "changing" })]);
  const facts = { groups: [moved], position: null, tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "entry"), 27648, facts)).toBe("risk $10.00");
});

test("nothing is said when it cannot be known", () => {
  const bare = group("n", [leg(1, "entry", 27648)]);
  const facts = { groups: [bare, openGroup()], position: null, tickValue: TICK_VALUE };

  expect(amountAt(lineOf(facts.groups, "entry"), 27648, facts)).toBe("");
  expect(amountAt(lineOf(facts.groups, "stop"), 27614, facts)).toBe("");
});

test("the brackets of a line are those of its own orders", () => {
  const groups = [waitingGroup("a", 1), waitingGroup("b", 21), group("c", [leg(31, "entry", 27700)]), openGroup()];
  const waiting = { quantity: 1, isOpen: false, entry: 27648, stop: 27631, target: 27682 };

  expect(bracketsOf(lineOf(groups.slice(0, 2), "entry"), groups)).toEqual([waiting, waiting]);
  expect(bracketsOf(lineOf(groups.slice(3), "stop"), groups)).toEqual([{ quantity: 2, isOpen: true, entry: null, stop: 27614, target: 27671 }]);
});
