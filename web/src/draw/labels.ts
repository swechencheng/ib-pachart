/** The words and numbers on the drawings. The library would write 6912.3 for 6912.25. */

import type { DrawingLabel } from "lightweight-charts-drawing";
import { changeText, priceText } from "../format.ts";
import type { InstrumentInfo } from "../protocol.ts";

/** What a price looks like. */
export type Grid = Pick<InstrumentInfo, "tickSize" | "decimals">;

const MINUTE = 60;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export const ticksOf = (price: number, { tickSize }: Grid): number => Math.round(price / tickSize);

/** Undefined for a label that stays as the library writes it. */
export function labelText(label: DrawingLabel, grid: Grid): string | undefined {
  switch (label.id) {
    case "fib-level":
      return `${label.coeff}  ${priceText(ticksOf(label.price ?? 0, grid), grid)}`;
    case "price-range": {
      const ticks = ticksOf(label.change, grid);
      return `${changeText(ticks, grid)}, ${counted(Math.abs(ticks), "tick")}`;
    }
    case "bars-range":
      return counted(Math.abs(label.bars), "bar");
    case "time-span":
      return spanText(Math.abs(label.seconds));
    case "caption":
      return "";
    default:
      return undefined;
  }
}

const counted = (count: number, thing: string): string => `${count} ${thing}${count === 1 ? "" : "s"}`;

function spanText(seconds: number): string {
  const parts: readonly (readonly [number, string])[] = [
    [Math.floor(seconds / DAY), "d"],
    [Math.floor((seconds % DAY) / HOUR), "h"],
    [Math.floor((seconds % HOUR) / MINUTE), "min"],
  ];
  return parts.flatMap(([count, unit]) => (count > 0 ? [`${count} ${unit}`] : [])).join(" ");
}
