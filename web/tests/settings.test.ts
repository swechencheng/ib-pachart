// @vitest-environment happy-dom
import { beforeEach, expect, test, vi } from "vitest";
import { readLevels, readQuantity, readRule, readSwitch, stored } from "../src/settings.ts";

beforeEach(() => localStorage.clear());

test("a choice survives a refresh", () => {
  stored(localStorage, "quantity", {}, readQuantity).value = { paper: 3 };

  expect(stored(localStorage, "quantity", {}, readQuantity).value).toEqual({ paper: 3 });
});

test.each(["{", '"three"', "3", "null", '{"paper":0}', '{"real":2.5}'])("damaged text %s counts as no choice", (text) => {
  localStorage.setItem("pachart.quantity", text);

  expect(stored(localStorage, "quantity", {}, readQuantity).value).toEqual({});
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

test("the bar count comes back where a page has stored under its old name that it is off, and what is switched off now stays off", async () => {
  const afterRefresh = async () => {
    vi.resetModules();
    return (await import("../src/settings.ts")).isBarCountShown;
  };
  localStorage.setItem("pachart.barCount", "false");

  const isShown = await afterRefresh();
  expect(isShown.value).toBe(true);

  isShown.value = false;
  expect((await afterRefresh()).value).toBe(false);
});

test("new level lines are shown until they are switched off", () => {
  const levels = readLevels({ yesterdayHigh: false, unknown: true });

  expect(levels).toMatchObject({ yesterdayHigh: false, yesterdayLow: true, todayOpen: true });
  expect(levels).not.toHaveProperty("unknown");
  expect(readLevels(3)).toBeNull();
});

test.each([
  [{ mode: "swing", ticks: {}, r: 2 }],
  [{ mode: "ticks", ticks: { ES: 8 }, r: 0 }],
  [{ mode: "ticks", ticks: { ES: 1, NQ: 1000 }, r: 20 }],
])("the exit rule %j is valid", (raw) => {
  expect(readRule(raw)).toEqual(raw);
});

test.each([
  [{ mode: "ticks", ticks: { ES: 8, NQ: 1001 }, r: 2 }],
  [{ mode: "ticks", ticks: { ES: "8" }, r: 2 }],
  [{ mode: "swing", ticks: 0, r: 2 }],
  [{ mode: "swing", ticks: null, r: 2 }],
  [{ mode: "swing", r: 2 }],
  [{ mode: "atr", ticks: {}, r: 2 }],
  [{ mode: "swing", ticks: {}, r: -1 }],
  [{ mode: "swing", ticks: {} }],
  ["swing"],
])("the exit rule %j is not valid", (raw) => {
  expect(readRule(raw)).toBeNull();
});

test("a rule from the time of one distance for all is the choice for the S&P, for which it was made", () => {
  localStorage.setItem("pachart.rule", '{"mode":"ticks","ticks":12,"r":3}');

  expect(stored(localStorage, "rule", null, readRule).value).toEqual({ mode: "ticks", ticks: { ES: 12 }, r: 3 });
});
