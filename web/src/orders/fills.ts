/** Fills as marks on the chart: one for everything that was bought or sold in one bar at one price. */

import { BAR_SECONDS } from "../data/types.ts";
import { priceText, timeText } from "../format.ts";
import type { Fill, InstrumentInfo, Side } from "../protocol.ts";

export interface FillMark {
  /** The start of the bar. */
  readonly bar: number;
  readonly price: number;
  readonly side: Side;
  /** A stop, a target or an exit: it has made the position smaller. */
  readonly isClosing: boolean;
  /** "14:35 Bought 2 at 6908.25", one for every minute. */
  readonly texts: readonly string[];
}

type Grid = Pick<InstrumentInfo, "tickSize" | "decimals">;

const barOf = ({ time }: Fill): number => Math.floor(time / BAR_SECONDS) * BAR_SECONDS;
const isClosing = ({ role }: Fill): boolean => role !== "entry";

export function fillMarks(fills: readonly Fill[], contractId: number, grid: Grid): readonly FillMark[] {
  const together = new Map<string, readonly Fill[]>();
  for (const fill of fills) {
    if (fill.contractId !== contractId) continue;
    const key = [barOf(fill), fill.price, fill.side, isClosing(fill)].join();
    together.set(key, [...(together.get(key) ?? []), fill]);
  }
  return [...together.values()].flatMap(([first, ...others]) => (first === undefined ? [] : markOf(first, others, grid)));
}

function markOf(first: Fill, others: readonly Fill[], grid: Grid): FillMark {
  const { price, side } = first;
  const byMinute = new Map<string, number>();
  for (const { time, quantity } of [first, ...others]) {
    const minute = timeText(time);
    byMinute.set(minute, (byMinute.get(minute) ?? 0) + quantity);
  }
  const done = side === 1 ? "Bought" : "Sold";
  const texts = [...byMinute].map(([minute, quantity]) => `${minute} ${done} ${quantity} at ${priceText(price, grid)}`);
  return { bar: barOf(first), price, side, isClosing: isClosing(first), texts };
}
