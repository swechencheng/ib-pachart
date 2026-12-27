import { expect, test } from "vitest";
import { excessOf, intentOf, isLooser, isWayOut, orderTypeAt, riskOf } from "../../src/trade/intent.ts";

test.each([
  [1, 0, false, "open"],
  [1, 2, false, "add"],
  [-1, -1, true, "add"],
  [-1, 1, false, "exit"],
  [-1, 1, true, "reverse"],
  [1, -3, true, "reverse"],
] as const)("side %i with a position of %i and reverse %s: %s", (side, position, isReversing, intent) => {
  expect(intentOf(side, position, isReversing)).toBe(intent);
});

test("a limit against the position is its target, whatever the ticket says about reversing", () => {
  const intents = [false, true].map((isReversing) => intentOf(-1, 2, isReversing, true));

  expect(intents).toEqual(["target", "target"]);
  expect([intentOf(1, 2, true, true), intentOf(1, 0, true, true)]).toEqual(["add", "open"]);
  expect((["open", "add", "exit", "reverse", "target"] as const).filter(isWayOut)).toEqual(["exit", "target"]);
});

test("the risk is the distance to the stop in dollars", () => {
  expect(riskOf(27648, 27631, 2, 1.25)).toBe(42.5);
  expect(riskOf(27631, 27648, 1, 1.25)).toBe(21.25);
});

test("above the market a buy is a stop and a sell a limit, below it is the other way round", () => {
  expect([orderTypeAt(1, 101, 100), orderTypeAt(-1, 101, 100)]).toEqual(["STP", "LMT"]);
  expect([orderTypeAt(1, 99, 100), orderTypeAt(-1, 99, 100)]).toEqual(["LMT", "STP"]);
  expect(orderTypeAt(1, 100, 100)).toBe("LMT");
});

test("a stop is behind the market when the price has gone through it, a limit when it lies on the other side of the quote", () => {
  expect([excessOf("STP", 1, 100, 104), excessOf("STP", -1, 100, 96)]).toEqual([4, 4]);
  expect([excessOf("LMT", 1, 104, 100), excessOf("LMT", -1, 96, 100)]).toEqual([4, 4]);
  expect([excessOf("STP", 1, 104, 100), excessOf("LMT", 1, 96, 100)]).toEqual([-4, -4]);
});

test("a sell stop is looser when it is lower, a buy stop when it is higher", () => {
  expect([isLooser(-1, 100, 99), isLooser(-1, 100, 101), isLooser(1, 100, 101), isLooser(1, 100, 99)]).toEqual([
    true,
    false,
    true,
    false,
  ]);
  expect(isLooser(-1, 100, 100)).toBe(false);
});
