// @vitest-environment happy-dom
import { beforeEach, expect, test } from "vitest";
import { hello, market, trade } from "../../src/state.ts";
import { chooseRule, ruleNow, ruleOf, usualRule } from "../../src/trade/rule.ts";
import { MES, NASDAQ, NQ, openPage, RULE } from "../fake_page.ts";

beforeEach(() => {
  openPage();
  if (hello.value === null) return;
  const instruments = [MES, { ...MES, symbol: "ES" }, NQ, { ...NQ, symbol: "MNQ" }];
  hello.value = { ...hello.value, instruments };
});

test("until the trader chooses something every symbol has what the server starts with", () => {
  expect([ruleOf("MES"), ruleOf("NQ")]).toEqual([RULE, { ...RULE, ticks: 80 }]);
  expect(ruleNow()).toEqual(RULE);

  market.value = NASDAQ;
  expect(ruleNow()).toEqual({ ...RULE, ticks: 80 });
});

test("a distance counts for the index on the charts, in its large and its small contract", () => {
  market.value = NASDAQ;

  chooseRule({ mode: "ticks", ticks: 40 });

  expect(["MES", "ES", "MNQ", "NQ"].map((symbol) => ruleOf(symbol).ticks)).toEqual([20, 20, 40, 40]);
});

test("the kind of stop and the target count everywhere and leave the distances alone", () => {
  chooseRule({ ticks: 12 });
  market.value = NASDAQ;

  chooseRule({ mode: "bar" });
  chooseRule({ r: 3 });

  expect(ruleOf("MES")).toEqual({ mode: "bar", ticks: 12, r: 3 });
  expect(ruleOf("NQ")).toEqual({ mode: "bar", ticks: 80, r: 3 });
});

test("a distance nobody has typed follows the configuration", () => {
  chooseRule({ mode: "bar" });
  const known = trade.value;
  const symbols = { MES: { maxChaseTicks: 4, rule: { ...RULE, ticks: 24 } } };

  trade.value = known && { ...known, limits: { ...known.limits, symbols } };

  expect(ruleOf("MES")).toEqual({ mode: "bar", ticks: 24, r: 2 });
});

test("before the server has said anything there is a rule all the same", () => {
  trade.value = null;

  expect(usualRule("MES")).toEqual({ mode: "swing", ticks: 20, r: 2 });
});
