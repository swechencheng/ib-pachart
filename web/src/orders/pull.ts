/** A line in the hand: turns the way of the pointer into prices, while the chart below stands still. */

import type { PriceChart } from "../chart/api.ts";
import type { Hold } from "./gesture.ts";
import type { Grip } from "./rows.ts";

/** Pulls from the price `start`. `onEnd` hears when the hand is empty again. */
export function pullFrom(start: number, grip: Grip, chart: PriceChart, onEnd: () => void): Hold {
  const releaseScale = chart.holdScale();
  chart.chart.clearCrosshairPosition(); // its label would hide the new price on the axis
  let last = start;
  const end = (finish: () => void) => (): void => {
    releaseScale();
    finish();
    onEnd();
  };
  return {
    move(dy) {
      const price = priceAt(chart, start, dy);
      if (price === null || price === last) return;
      last = price;
      grip.move(price);
    },
    drop: end(grip.drop),
    cancel: end(grip.cancel),
  };
}

/** The tick at this distance from the start. A line never leaves the pane, unless it has come from outside. */
function priceAt({ chart, yOf, ticksAt }: PriceChart, start: number, dy: number): number | null {
  const from = yOf(start);
  if (from === null) return null;
  const [top, bottom] = [Math.min(0, from), Math.max(chart.paneSize().height, from)];
  const price = ticksAt(Math.min(Math.max(from + dy, top), bottom));
  const y = price === null ? null : yOf(price);
  if (price === null || y === null) return null;
  return y < top ? price - 1 : y > bottom ? price + 1 : price;
}
