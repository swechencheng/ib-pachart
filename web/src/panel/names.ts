/** What the keys of the entries and the position are called. */

import type { Side } from "../protocol.ts";
import type { Intent } from "../trade/intent.ts";

/** The keys for entries: behind the last bar, behind the running one, at the market, or at the price in the ticket. */
export type KeyKind = "now" | "close" | "market" | "price";

/**
 * How an entry gets in: a stop behind the last bar at once (`now`) or behind the running one when it has closed
 * (`close`), at the market, or at a price of the trader as a stop or a limit.
 */
export type Way = "now" | "close" | "market" | "stop" | "limit";

const PLACES = { now: "stop", close: "close", stop: "stop", limit: "limit" } as const;
const VERBS = { add: "Add", exit: "Exit", reverse: "Reverse" } as const;

export function entryName(way: Way, side: Side, intent: Intent): string {
  if (intent === "target") return "Set target";
  const verb = intent === "open" ? (side === 1 ? "Buy" : "Sell") : VERBS[intent];
  if (way === "market") return verb;
  const isOrderType = intent === "open" && way !== "close";
  return isOrderType ? `${verb} ${PLACES[way]}` : `${verb} at ${PLACES[way]}`;
}

/** An armed entry keeps the number of contracts it was armed with. */
export function armedName(side: Side, armed: number, chosen: number): string {
  const name = side === 1 ? "Armed to buy" : "Armed to sell";
  return armed === chosen ? name : `${name} ${armed}`;
}

/** The desk writes its texts for the middle of a line. */
export function sentence(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function positionName(quantity: number): string {
  return `${quantity > 0 ? "Long" : "Short"} ${Math.abs(quantity)}`;
}
