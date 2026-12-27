import { expect, test } from "vitest";
import { breakEvenPrice, exitText } from "../../src/panel/exits.ts";
import type { Leg } from "../../src/protocol.ts";
import { workingExits } from "../../src/trade/exits.ts";
import { MES, positionOf } from "../fake_page.ts";
import { group, leg, openGroup, waitingGroup } from "../orders/build.ts";

const ids = (legs: readonly Leg[]): readonly number[] => legs.map(({ orderId }) => orderId);

test("the exits that work for the position: not those of a waiting entry, nor what the broker has lost", () => {
  const groups = [
    openGroup("a", 1),
    waitingGroup("b", 11),
    group("c", [leg(21, "stop", 27620, { status: "unknown" }), leg(22, "stop", 27621, { status: "changing" })]),
    group("d", [leg(31, "stop", 27620, { quantity: 1, filled: 1 }), leg(32, "exit", null)]),
    group("e", [leg(41, "stop", 27620, { status: "pending" })]),
  ];

  expect(ids(workingExits(groups, "stop"))).toEqual([2, 22]);
  expect(ids(workingExits(groups, "target"))).toEqual([1]);
});

test("an exit that is left of a trade whose contracts are gone ends nothing any more", () => {
  const over = group("a", [leg(1, "target", 27671)], { open: 0 });

  expect(workingExits([over], "target")).toEqual([]);
});

test("an exit that is filled in part counts for the rest", () => {
  const partly = group("a", [leg(1, "stop", 27614, { quantity: 2, filled: 1 })], { quantity: 2, open: 1 });

  expect(exitText("stop", positionOf(1), [partly], MES)).toBe("stop 6903.50, −$23.75");
});

test("one price: where it is and what it brings", () => {
  const groups = [openGroup("a", 1)];

  expect(exitText("stop", positionOf(2), groups, MES)).toBe("stop 6903.50, −$47.50");
  expect(exitText("target", positionOf(2), groups, MES)).toBe("target 6917.75, +$95.00");
});

test("a stop behind the entry of a short brings a gain", () => {
  const short = group("a", [leg(1, "stop", 27620, { side: 1 })], { side: -1 });

  expect(exitText("stop", positionOf(-1), [short], MES)).toBe("stop 6905.00, +$16.25");
});

test("several prices are counted and added up, the same price twice is one", () => {
  const one = group("a", [leg(1, "stop", 27614), leg(2, "target", 27671)]);
  const same = group("b", [leg(3, "stop", 27614), leg(4, "target", 27671)]);
  const other = group("c", [leg(5, "stop", 27623), leg(6, "target", 27681)]);

  expect(exitText("stop", positionOf(2), [one, same], MES)).toBe("stop 6903.50, −$47.50");
  expect(exitText("stop", positionOf(3), [one, same, other], MES)).toBe("2 stops, −$60.00");
  expect(exitText("target", positionOf(3), [one, same, other], MES)).toBe("2 targets, +$155");
});

test("no exits", () => {
  expect(exitText("stop", positionOf(1), [], MES)).toBe("no stop");
  expect(exitText("target", positionOf(1), [], MES)).toBe("no target");
});

test("stops that cover only a part of the position say so", () => {
  const covered = group("a", [leg(1, "stop", 27614)]);
  const bare = group("b", []);

  expect(exitText("stop", positionOf(2), [covered, bare], MES)).toBe("stop for 1 of 2");
});

test("an order the broker has not answered yet counts with the price it was sent with", () => {
  const sending = group("a", [leg(1, "stop", null, { asked: 27614, status: "sending" })]);
  const unpriced = group("b", [leg(2, "stop", null, { status: "sending" })]);

  expect(exitText("stop", positionOf(1), [sending], MES)).toBe("stop 6903.50, −$23.75");
  expect(exitText("stop", positionOf(1), [unpriced], MES)).toBe("no stop");
});

test("break even is one tick on the winning side of the average entry, as the desk rounds it", () => {
  expect(breakEvenPrice(positionOf(1, 27633))).toBe(27634);
  expect(breakEvenPrice(positionOf(2, 27633.5))).toBe(27635);
  expect(breakEvenPrice(positionOf(-1, 27633))).toBe(27632);
  expect(breakEvenPrice(positionOf(-2, 27633.5))).toBe(27632);
});
