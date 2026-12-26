import { expect, test } from "vitest";
import { shortMoney, shortResult } from "../../src/panel/amounts.ts";

test("small amounts have their cents, large ones are told in whole dollars", () => {
  expect([23.75, 99.99, 100, 371.5, 1249.5].map(shortMoney)).toEqual(["$23.75", "$99.99", "$100", "$372", "$1250"]);
  expect([47.5, 0, -99.5, -100, -1250.25, 2500].map(shortResult)).toEqual(["+$47.50", "$0.00", "−$99.50", "−$100", "−$1250", "+$2500"]);
});
