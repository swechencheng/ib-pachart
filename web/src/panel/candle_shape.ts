/** Where the two bars of the signal pad stand in their picture, in percent from its top: one scale for both. */

import type { Bar } from "../data/types.ts";
import type { PadBars } from "./painted.ts";

export interface CandleShape {
  readonly high: number;
  readonly low: number;
  readonly bodyTop: number;
  readonly bodyHeight: number;
  readonly highLabel: number;
  readonly lowLabel: number;
  readonly isUp: boolean;
}

export interface CandleShapes {
  readonly final: CandleShape | null;
  readonly running: CandleShape | null;
}

const TOP = 8;
const BOTTOM = 92;
const MIDDLE = 50;
/** A body without height would not be drawn at all. */
const MIN_BODY = 0.5;
/** Two lines of small text in the lowest picture there is. */
const LABEL_DISTANCE = 20;

export function shapesOf({ final, running }: PadBars): CandleShapes {
  const bars = [final, running].filter((bar) => bar !== null);
  const highest = Math.max(...bars.map(({ high }) => high));
  const lowest = Math.min(...bars.map(({ low }) => low));
  const placeOf = (price: number): number =>
    highest === lowest ? MIDDLE : TOP + ((highest - price) / (highest - lowest)) * (BOTTOM - TOP);
  const shapeOf = (bar: Bar | null): CandleShape | null => (bar === null ? null : placed(bar, placeOf));
  return { final: shapeOf(final), running: shapeOf(running) };
}

function placed({ open, high, low, close }: Bar, placeOf: (price: number) => number): CandleShape {
  const bodyTop = placeOf(Math.max(open, close));
  const [top, bottom] = [placeOf(high), placeOf(low)];
  return {
    high: top,
    low: bottom,
    bodyTop,
    bodyHeight: Math.max(MIN_BODY, placeOf(Math.min(open, close)) - bodyTop),
    ...labelsOf(top, bottom),
    isUp: close >= open,
  };
}

/** Beside high and low, but never on top of each other nor out of the picture. */
function labelsOf(high: number, low: number): Pick<CandleShape, "highLabel" | "lowLabel"> {
  if (low - high >= LABEL_DISTANCE) return { highLabel: high, lowLabel: low };
  const middle = Math.min(Math.max((high + low) / 2, TOP + LABEL_DISTANCE / 2), BOTTOM - LABEL_DISTANCE / 2);
  return { highLabel: middle - LABEL_DISTANCE / 2, lowLabel: middle + LABEL_DISTANCE / 2 };
}
