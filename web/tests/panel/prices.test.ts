import { beforeEach, expect, test } from "vitest";
import { priceComplaint, readPrice, readPriceNear, stepPrice, writePrice } from "../../src/panel/prices.ts";
import { market } from "../../src/state.ts";
import { MES, openPage } from "../fake_page.ts";

beforeEach(() => void openPage());

test("a price near the market, with a point or a comma, and with nothing behind it yet", () => {
  expect(["6905.25", "6905,25", " 6905.25 ", "6905.", "6905"].map(readPrice)).toEqual([27621, 27621, 27621, 27620, 27620]);
});

test("what lies more than a fifth away is a slip of the finger", () => {
  expect(readPriceNear("6000", MES, 20_000)).toBe(24_000);
  expect(readPriceNear("6000.25", MES, 20_000)).toBeNull();
  expect(readPriceNear("4000", MES, 20_000)).toBe(16_000);
  expect(readPriceNear("3999.75", MES, 20_000)).toBeNull();
  expect(readPriceNear("6000.25", MES, null)).toBe(24_001);
});

test("the arrows never lead below the first tick", () => {
  expect(stepPrice(5, -4)).toBe(1);
  expect(stepPrice(4, -4)).toBeNull();
});

test("without a contract on the charts there are no prices", () => {
  market.value = null;

  expect(writePrice(27620)).toBe("");
  expect(readPrice("6905")).toBeNull();
  expect(priceComplaint()).toBe("There are no prices yet.");
});
