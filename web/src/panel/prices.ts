/** Prices of the shown contract as text, for the fields somebody types into. */

import { parsePrice, priceText } from "../format.ts";
import { lastPrice, market } from "../state.ts";

/** Farther from the market no price is meant, and none could trade: the exchange stops 20 % away from yesterday's close. */
const MAX_DISTANCE = 0.2;

export function writePrice(ticks: number): string {
  const instrument = market.peek()?.instrument;
  return instrument === undefined ? "" : priceText(ticks, instrument);
}

/** Null for everything that is no price near the market. On the way to a price a point at the end is fine. */
export function readPrice(text: string): number | null {
  const [instrument, last] = [market.peek()?.instrument, lastPrice.peek()];
  if (instrument === undefined) return null;
  const price = parsePrice(text.trim().replace(/[.,]$/, ""), instrument);
  const isFar = price !== null && last !== null && Math.abs(price - last) > last * MAX_DISTANCE;
  return isFar ? null : price;
}

export function stepPrice(from: number, by: number): number | null {
  return from + by > 0 ? from + by : null;
}

export function priceComplaint(): string {
  return `Price: a multiple of ${market.peek()?.instrument.tickSize ?? "the tick"} near the market.`;
}
