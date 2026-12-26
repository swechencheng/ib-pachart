/** Prices as text, for the fields somebody types into. */

import { parsePrice, priceText } from "../format.ts";
import type { InstrumentInfo } from "../protocol.ts";
import { lastPrice, market } from "../state.ts";

/** Farther from the market no price is meant, and none could trade: the exchange stops 20 % away from yesterday's close. */
const MAX_DISTANCE = 0.2;

/** Null for everything that is no price near `near`. On the way to a price a point at the end is fine. */
export function readPriceNear(text: string, instrument: InstrumentInfo, near: number | null): number | null {
  const price = parsePrice(text.trim().replace(/[.,]$/, ""), instrument);
  const isFar = price !== null && near !== null && Math.abs(price - near) > near * MAX_DISTANCE;
  return isFar ? null : price;
}

export function complaintAbout({ tickSize }: Pick<InstrumentInfo, "tickSize">): string {
  return `Price: a multiple of ${tickSize} near the market.`;
}

export function stepPrice(from: number, by: number): number | null {
  return from + by > 0 ? from + by : null;
}

// --- of the contract on the charts ---

export function writePrice(ticks: number): string {
  const instrument = market.peek()?.instrument;
  return instrument === undefined ? "" : priceText(ticks, instrument);
}

export function readPrice(text: string): number | null {
  const instrument = market.peek()?.instrument;
  return instrument === undefined ? null : readPriceNear(text, instrument, lastPrice.peek());
}

export function priceComplaint(): string {
  const instrument = market.peek()?.instrument;
  return instrument === undefined ? "There are no prices yet." : complaintAbout(instrument);
}
