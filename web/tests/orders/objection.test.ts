import { expect, test } from "vitest";
import { objectionTo } from "../../src/orders/objection.ts";
import { bracketsOf } from "../../src/orders/worth.ts";
import type { Group, Role } from "../../src/protocol.ts";
import { group, leg, lineOf, openGroup, waitingGroup } from "./build.ts";

const MARKET = { last: 27640, bid: 27640, ask: 27641 };

const at = (groups: readonly Group[], role: Role, price: number, market: Parameters<typeof objectionTo>[2] = MARKET): string => {
  const line = lineOf(groups, role);
  return objectionTo(line, price, market, bracketsOf(line, groups));
};

const shortGroup = group("s", [leg(1, "target", 27600, { side: 1 }), leg(2, "stop", 27660, { side: 1 })], { side: -1 });

test("the stop of a long stays below the market", () => {
  expect(at([openGroup()], "stop", 27639)).toBe("");
  expect(at([openGroup()], "stop", 27640)).toBe("The stop must stay below the market. To get out now, use Close.");
});

test("the stop of a short stays above the market, the ask included", () => {
  expect(at([shortGroup], "stop", 27642)).toBe("");
  expect(at([shortGroup], "stop", 27641)).toBe("The stop must stay above the market. To get out now, use Close.");
});

test("a target may rest at the other side of the spread but not trade at once", () => {
  expect(at([openGroup()], "target", 27641)).toBe("");
  expect(at([openGroup()], "target", 27640)).toBe("The target must stay above the market. To get out now, use Close.");
  expect(at([shortGroup], "target", 27640)).toBe("");
  expect(at([shortGroup], "target", 27641)).toBe("The target must stay below the market. To get out now, use Close.");
});

test("exits that wait are measured from their entry, wherever the market is", () => {
  expect(at([waitingGroup()], "stop", 27645)).toBe("");
  expect(at([waitingGroup()], "stop", 27648)).toBe("The stop must stay below its entry.");
  expect(at([waitingGroup()], "target", 27649)).toBe("");
  expect(at([waitingGroup()], "target", 27648)).toBe("The target must stay above its entry.");
});

test("they are still measured from it while the broker confirms another price", () => {
  const [entry, target, stop] = waitingGroup().legs;
  if (entry === undefined || target === undefined || stop === undefined) throw new Error("no such orders");
  const changing = { ...waitingGroup(), legs: [entry, target, { ...stop, asked: 27635, status: "changing" as const }] };

  expect(at([changing], "stop", 27645)).toBe("");
  expect(at([changing], "stop", 27648)).toBe("The stop must stay below its entry.");
});

test("a stop for several entries stays below all of them", () => {
  const nearer = group("n", [leg(5, "entry", 27638, { type: "LMT" }), leg(6, "stop", 27631, { status: "held" })], { open: 0 });

  expect(at([waitingGroup(), nearer], "stop", 27637)).toBe("");
  expect(at([waitingGroup(), nearer], "stop", 27638)).toBe("The stop must stay below its entry.");
});

test("while an entry is filled in part its exits stay clear of the market and of the rest of it", () => {
  const partly = group("p", [leg(1, "entry", 27630, { type: "LMT", quantity: 2, filled: 1 }), leg(2, "stop", 27620)]);

  expect(at([partly], "stop", 27629)).toBe("");
  expect(at([partly], "stop", 27630)).toBe("The stop must stay below its entry.");
  expect(at([partly], "stop", 27640)).toBe("The stop must stay below the market. To get out now, use Close.");
});

test("an entry stays between its stop and its target", () => {
  const wide = { last: 27000, bid: 27000, ask: 27001 };

  expect(at([waitingGroup()], "entry", 27632, wide)).toBe("");
  expect(at([waitingGroup()], "entry", 27631, wide)).toBe("The entry must stay above its stop.");
  expect(at([waitingGroup()], "entry", 27681, wide)).toBe("");
  expect(at([waitingGroup()], "entry", 27682, wide)).toBe("The entry must stay below its target.");
});

test("a short entry stays between them the other way round", () => {
  const exits = [leg(2, "target", 27586, { side: 1, status: "held" }), leg(3, "stop", 27637, { side: 1, status: "held" })];
  const groups = [group("s", [leg(1, "entry", 27620, { side: -1 }), ...exits], { side: -1, open: 0 })];
  const wide = { last: 28000, bid: 28000, ask: 28001 };

  expect(at(groups, "entry", 27636, wide)).toBe("");
  expect(at(groups, "entry", 27637, wide)).toBe("The entry must stay below its stop.");
  expect(at(groups, "entry", 27587, wide)).toBe("");
  expect(at(groups, "entry", 27586, wide)).toBe("The entry must stay above its target.");
});

test("a waiting exit without an entry to measure it from is left to the server", () => {
  expect(at([group("x", [leg(3, "stop", 27631, { status: "held" })], { open: 0 })], "stop", 27700)).toBe("");
});

test("an entry that would be filled at once is not a waiting order any more", () => {
  expect(at([waitingGroup()], "entry", 27642)).toBe("");
  expect(at([waitingGroup()], "entry", 27641)).toBe("A buy stop must stay above the market. To get in now, use Fill now.");
});

test("a limit to sell stays above the market", () => {
  const groups = [group("l", [leg(1, "entry", 27650, { side: -1, type: "LMT" })], { side: -1 })];

  expect(at(groups, "entry", 27641)).toBe("");
  expect(at(groups, "entry", 27640)).toBe("A sell limit must stay above the market. To get in now, use Fill now.");
});

test("a stop is measured from the last price when that is worse than the quote", () => {
  expect(at([openGroup()], "stop", 27638, { last: 27638, bid: 27640, ask: 27641 })).not.toBe("");
  expect(at([shortGroup], "stop", 27644, { last: 27644, bid: 27640, ask: 27641 })).not.toBe("");
});

test("a limit waits for the quote, whatever the last trade was", () => {
  expect(at([openGroup()], "target", 27641, { last: 27645, bid: 27640, ask: 27641 })).toBe("");
  expect(at([shortGroup], "target", 27640, { last: 27635, bid: 27640, ask: 27641 })).toBe("");
});

test("the last price has to do when there is no quote", () => {
  const quiet = { last: 27640, bid: null, ask: null };

  expect(at([openGroup()], "target", 27640, quiet)).not.toBe("");
  expect(at([openGroup()], "target", 27641, quiet)).toBe("");
});

test("without any price nothing can be said against a move", () => {
  const nothing = { last: null, bid: null, ask: null };

  expect(at([openGroup()], "stop", 99_999, nothing)).toBe("");
  expect(at([openGroup()], "target", 1, nothing)).toBe("");
});
