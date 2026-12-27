/** What an entry means while a position is open, and what it risks. The server decides the same way. */

import type { Side } from "../protocol.ts";

/**
 * `open`: flat, a new trade. `add`: more in the same direction, with the exits that are there already.
 * `exit`: against the position, ends it. `reverse`: against the position, ends it and opens the opposite one.
 */
export type Intent = "open" | "add" | "exit" | "reverse";

export function intentOf(side: Side, position: number, isReversing: boolean): Intent {
  if (position === 0) return "open";
  if (Math.sign(position) === side) return "add";
  return isReversing ? "reverse" : "exit";
}

/** Dollars that are lost when the stop is hit, before commission. */
export function riskOf(entry: number, stop: number, quantity: number, tickValue: number): number {
  return Math.abs(entry - stop) * quantity * tickValue;
}

/** Whether an order at `price` waits as a stop or as a limit: a buy above the market is a stop. */
export function orderTypeAt(side: Side, price: number, market: number): "STP" | "LMT" {
  return (price - market) * side > 0 ? "STP" : "LMT";
}

/**
 * How many ticks the market has gone through a stop, or a limit lies beyond the market: such an order is filled at once.
 * Below zero while it would wait.
 */
export function excessOf(type: "STP" | "LMT", side: Side, price: number, market: number): number {
  return (market - price) * side * (type === "STP" ? 1 : -1);
}

/** Whether a stop at `to` protects less than one at `from`; `side` is that of the stop order. */
export function isLooser(side: Side, from: number, to: number): boolean {
  return (to - from) * side > 0;
}
