import { expect, test } from "vitest";
import { armedName, entryName, positionName, type Way } from "../../src/panel/names.ts";
import type { Intent } from "../../src/trade/intent.ts";

const buys = (way: Way, intent: Intent): string => entryName(way, 1, intent);
const sells = (way: Way, intent: Intent): string => entryName(way, -1, intent);

test("without a position the keys buy and sell", () => {
  expect([buys("now", "open"), buys("close", "open"), buys("market", "open"), buys("stop", "open"), buys("limit", "open")]).toEqual([
    "Buy stop",
    "Buy at close",
    "Buy",
    "Buy stop",
    "Buy limit",
  ]);
  expect([sells("now", "open"), sells("close", "open"), sells("market", "open"), sells("limit", "open")]).toEqual([
    "Sell stop",
    "Sell at close",
    "Sell",
    "Sell limit",
  ]);
});

test("with one they say what happens to it, whichever side they are on", () => {
  expect([buys("now", "add"), sells("close", "add"), buys("market", "add"), sells("limit", "add")]).toEqual([
    "Add at stop",
    "Add at close",
    "Add",
    "Add at limit",
  ]);
  expect([sells("now", "exit"), buys("close", "exit"), sells("market", "exit"), buys("stop", "exit")]).toEqual([
    "Exit at stop",
    "Exit at close",
    "Exit",
    "Exit at stop",
  ]);
  expect([sells("now", "reverse"), sells("close", "reverse"), buys("market", "reverse")]).toEqual([
    "Reverse at stop",
    "Reverse at close",
    "Reverse",
  ]);
});

test("an armed entry says what it waits to do, and for how many contracts when the ticket now says another number", () => {
  expect(armedName(1, 1, 1)).toBe("Armed to buy");
  expect(armedName(-1, 2, 2)).toBe("Armed to sell");
  expect(armedName(-1, 1, 3)).toBe("Armed to sell 1");
});

test("a position", () => {
  expect(positionName(2)).toBe("Long 2");
  expect(positionName(-3)).toBe("Short 3");
});
