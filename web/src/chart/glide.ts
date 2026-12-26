/** The close of the running bar moves to a new price instead of jumping. Only the drawing: everything else uses the exact price. */

import type { Bar } from "../data/types.ts";

/** 96 % of the way after 80 ms. */
const TIME_CONSTANT_MS = 25;
/** The price came some time before the first frame. Nobody knows when, and the movement should start in that frame. */
const FIRST_STEP_MS = 8;
/** A distance in physical pixels nobody sees. */
const INVISIBLE = 0.5;

export interface Glide {
  /** Where the close of the running bar is drawn in the frame at `now`; the exact close once it has arrived. */
  next(bar: Bar, now: number): number;
  /** Forgets the way: the close of this bar is drawn where it is. */
  jump(bar: Bar | undefined): void;
}

export interface GlideOptions {
  readonly isOff: () => boolean;
  /** The distance of two closes on the screen, in physical pixels. */
  readonly pixels: (from: number, to: number) => number;
}

export function createGlide({ isOff, pixels }: GlideOptions): Glide {
  let time: number | null = null;
  let drawn = 0;
  let movedAt: number | null = null;

  const jump = (bar: Bar | undefined): void => {
    time = bar?.time ?? null;
    drawn = bar?.close ?? 0;
    movedAt = null;
  };
  const arrive = (bar: Bar): number => {
    jump(bar);
    return drawn;
  };

  return {
    next(bar, now) {
      // A new bar has nothing to do with the end of the old one.
      if (bar.time !== time || isOff()) return arrive(bar);
      // A frame carries the time at which it began, which can lie before the last call.
      const elapsed = movedAt === null ? FIRST_STEP_MS : Math.max(0, now - movedAt);
      const rest = (drawn - bar.close) * Math.exp(-elapsed / TIME_CONSTANT_MS);
      const close = Math.min(bar.high, Math.max(bar.low, bar.close + rest));
      if (pixels(close, bar.close) < INVISIBLE) return arrive(bar);
      drawn = close;
      movedAt = now;
      return drawn;
    },
    jump,
  };
}
