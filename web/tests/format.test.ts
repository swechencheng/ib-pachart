import { expect, test } from "vitest";
import { changeText, clockText, parsePrice, priceText, resultText, sentence } from "../src/format.ts";

const mes = { tickSize: 0.25, decimals: 2 };
const mbt = { tickSize: 5, decimals: 0 };

test("prices have the decimals of their instrument", () => {
  expect(priceText(27645, mes)).toBe("6911.25");
  expect(priceText(27648, mes)).toBe("6912.00");
  expect(priceText(17705, mbt)).toBe("88525");
});

test.each([
  ["6911.25", 27645],
  [" 6911,5 ", 27646],
  ["6911", 27644],
  ["6911.3", null],
  ["", null],
  ["abc", null],
  ["-5", null],
  ["0", null],
  ["6911.25.1", null],
])("the typed price %j is read as %j ticks", (text, ticks) => {
  expect(parsePrice(text, mes)).toBe(ticks);
});

test("results and changes carry their sign, zero has none", () => {
  expect(resultText(15)).toBe("+$15.00");
  expect(resultText(-23.75)).toBe("\u2212$23.75");
  expect(resultText(-0.001)).toBe("$0.00");
  expect(changeText(50, mes)).toBe("+12.50");
  expect(changeText(-1, mes)).toBe("\u22120.25");
});

test.each([
  [0.625, "$0.63"], // half a tick of MES: two contracts that were bought one tick apart
  [3.125, "$3.13"],
])("a loss of %d dollars is rounded like a gain", (dollars, amount) => {
  expect(resultText(dollars)).toBe(`+${amount}`);
  expect(resultText(-dollars)).toBe(`\u2212${amount}`);
});

test("the clock counts whole seconds down and never shows less than zero", () => {
  expect(clockText(299.2)).toBe("5:00");
  expect(clockText(247)).toBe("4:07");
  expect(clockText(0.2)).toBe("0:01");
  expect(clockText(-3)).toBe("0:00");
  expect(clockText(62585)).toBe("17:23:05");
});

test("a text of the server begins with a capital, a symbol stays as it is", () => {
  expect(sentence("the market is closed")).toBe("The market is closed");
  expect(sentence("MES buy stop is cancelled")).toBe("MES buy stop is cancelled");
  expect(sentence("")).toBe("");
});
