/** Where the stop and the target of the next trade go: what the trader has chosen, else what the server starts with. */

import type { ExitRule } from "../protocol.ts";
import { exitRule } from "../settings.ts";
import { market, trade } from "../state.ts";

/** Only for the first moments, until the server has said what it starts with. Nothing can be sent before that. */
const FALLBACK: ExitRule = { mode: "swing", ticks: 20, r: 2 };

/** What the server starts with. Every index has distances of its own. */
export function usualRule(symbol: string): ExitRule {
  return trade.value?.limits.symbols[symbol]?.rule ?? FALLBACK;
}

export function ruleOf(symbol: string): ExitRule {
  return exitRule.value ?? usualRule(symbol);
}

/** The rule of the symbol on the charts: every entry follows it. */
export function ruleNow(): ExitRule {
  return ruleOf(market.value?.symbol ?? "");
}
