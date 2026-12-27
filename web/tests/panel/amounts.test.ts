import { expect, test } from "vitest";
import { shortMoney, shortResult } from "../../src/panel/amounts.ts";

test("small amounts have their cents, large ones are told in whole dollars", () => {
  expect([23.75, 99.99, 100, 371.5, 1249.5].map(shortMoney)).toEqual(["$23.75", "$99.99", "$100", "$372", "$1250"]);
  expect([47.5, 0, -99.5, -100, -1250.25, 2500].map(shortResult)).toEqual(["+$47.50", "$0.00", "−$99.50", "−$100", "−$1250", "+$2500"]);
});

test("a loss is rounded like the risk that was taken", () => {
  expect([112.5, 122.5].map(shortMoney)).toEqual(["$113", "$123"]); // 9 ticks of ES, 98 of MES
  expect([-112.5, -122.5, 122.5].map(shortResult)).toEqual(["−$113", "−$123", "+$123"]);
});

test("the noise of an average entry does not take a dollar away", () => {
  const average = 137933 / 5; // ticks
  const loss = (27519 - average) * 5 * 1.25;
  expect(loss).not.toBe(-422.5);
  expect(shortResult(loss)).toBe("−$423");
});
