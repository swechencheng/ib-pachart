/** Small builders for the tests of the data layer. */

import type { SessionRow } from "../../src/protocol.ts";
import type { Bar } from "../../src/data/types.ts";

export const DAY = 86_400;
export const HOUR = 3_600;
/** Monday 2027-01-04 18:00 New York: the open of the session of Tuesday. */
export const OPEN = 1_799_190_000 - (1_799_190_000 % HOUR);

/** A session of 23 hours with regular hours from 15:30 to 22:15 hours after midnight in this toy calendar. */
export function session(date: string, open: number): SessionRow {
  return [date, open, open + 23 * HOUR, open + 15.5 * HOUR, open + 22.25 * HOUR];
}

export const bar = (time: number, open: number, high: number, low: number, close: number): Bar => ({
  time,
  open,
  high,
  low,
  close,
});

/** Bars that follow each other every five minutes, each closing at the given price. */
export function closes(start: number, prices: readonly number[]): readonly Bar[] {
  return prices.map((price, index) => {
    const open = prices[index - 1] ?? price;
    return bar(start + index * 300, open, Math.max(open, price) + 1, Math.min(open, price) - 1, price);
  });
}
