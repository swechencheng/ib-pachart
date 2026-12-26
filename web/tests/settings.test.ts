// @vitest-environment happy-dom
import { beforeEach, expect, test } from "vitest";
import { readLevels, readQuantity, readRule, readSwitch, stored } from "../src/settings.ts";

beforeEach(() => localStorage.clear());

test("a choice survives a refresh", () => {
  stored(localStorage, "quantity", 1, readQuantity).value = 3;

  expect(stored(localStorage, "quantity", 1, readQuantity).value).toBe(3);
});

test.each(["{", '"three"', "0", "2.5", "null"])("damaged text %s counts as no choice", (text) => {
  localStorage.setItem("pachart.quantity", text);

  expect(stored(localStorage, "quantity", 1, readQuantity).value).toBe(1);
});

test("a storage that refuses to work does not stop the page", () => {
  const blocked = {
    getItem: () => {
      throw new DOMException("blocked");
    },
    setItem: () => {
      throw new DOMException("blocked");
    },
  } as unknown as Storage;

  const choice = stored(blocked, "switch", false, readSwitch);
  choice.value = true;

  expect(choice.value).toBe(true);
});

test("new level lines are shown until they are switched off", () => {
  const levels = readLevels({ yesterdayHigh: false, unknown: true });

  expect(levels).toMatchObject({ yesterdayHigh: false, yesterdayLow: true, todayOpen: true });
  expect(levels).not.toHaveProperty("unknown");
  expect(readLevels(3)).toBeNull();
});

test.each([
  [{ mode: "swing", ticks: 20, r: 2 }, true],
  [{ mode: "ticks", ticks: 8, r: 0 }, true],
  [{ mode: "ticks", ticks: 1000, r: 20 }, true],
  [{ mode: "ticks", ticks: 1001, r: 2 }, false],
  [{ mode: "atr", ticks: 20, r: 2 }, false],
  [{ mode: "swing", ticks: 0, r: 2 }, false],
  [{ mode: "swing", ticks: 20, r: -1 }, false],
  [{ mode: "swing", ticks: 20 }, false],
  ["swing", false],
])("the exit rule %j is valid: %s", (raw, isValid) => {
  expect(readRule(raw) !== null).toBe(isValid);
});
