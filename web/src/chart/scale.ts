/** Prices in ticks and their places on the screen. */

import type { ISeriesApi } from "lightweight-charts";

export interface TickScale {
  /** The y coordinate of a price; null while the chart is empty. */
  yOf(ticks: number): number | null;
  /** The nearest tick at a y coordinate. */
  ticksAt(y: number): number | null;
  /** Keeps the scale still until the result has been called. */
  hold(): () => void;
}

export function createTickScale(candles: ISeriesApi<"Candlestick">, tickSize: () => number): TickScale {
  let holds = 0;
  let wasAutomatic = false;

  const release = (): void => {
    holds -= 1;
    if (holds === 0 && wasAutomatic) candles.priceScale().setAutoScale(true);
  };

  return {
    yOf: (ticks) => candles.priceToCoordinate(ticks * tickSize()),
    ticksAt(y) {
      const price = candles.coordinateToPrice(y);
      return price === null ? null : Math.round(price / tickSize());
    },
    hold() {
      const scale = candles.priceScale();
      if (holds === 0) wasAutomatic = scale.options().autoScale;
      holds += 1;
      scale.setAutoScale(false);
      let isHeld = true;
      return () => {
        if (isHeld) release();
        isHeld = false;
      };
    },
  };
}
