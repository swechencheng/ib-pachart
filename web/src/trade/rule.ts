/** Where the stop and the target of the next trade go: what the trader has chosen, else what the server starts with. */

import type { ExitRule } from "../protocol.ts";
import { chosenRule } from "../settings.ts";
import { hello, market, trade } from "../state.ts";

/** Only for the first moments, until the server has said what it starts with. Nothing can be sent before that. */
const FALLBACK: ExitRule = { mode: "swing", ticks: 20, r: 2 };

/** What the server starts with. Every index has distances of its own. */
export function usualRule(symbol: string): ExitRule {
  return trade.value?.limits.symbols[symbol]?.rule ?? FALLBACK;
}

export function ruleOf(symbol: string): ExitRule {
  const [usual, chosen] = [usualRule(symbol), chosenRule.value];
  if (chosen === null) return usual;
  const family = hello.value?.instruments.find((instrument) => instrument.symbol === symbol)?.family ?? "";
  return { ...chosen, ticks: chosen.ticks[family] ?? usual.ticks };
}

/** The rule of the symbol on the charts: every entry follows it. */
export function ruleNow(): ExitRule {
  return ruleOf(market.value?.symbol ?? "");
}

/** The kind of stop and the target count for every symbol, a distance only for the index on the charts. */
export function chooseRule(change: Partial<ExitRule>): void {
  const { mode, r } = { ...ruleNow(), ...change };
  const [known, family] = [chosenRule.value?.ticks ?? {}, market.value?.instrument.family];
  const ticks = change.ticks === undefined || family === undefined ? known : { ...known, [family]: change.ticks };
  chosenRule.value = { mode, ticks, r };
}
