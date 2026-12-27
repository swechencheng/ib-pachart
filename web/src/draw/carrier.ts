/** Lets the drawings lie above the averages, whose lines would run across their numbers and words. */

import { type ISeriesApi, type ISeriesPrimitive, LineSeries, type SeriesType, type Time } from "lightweight-charts";
import type { PriceChart } from "../chart/api.ts";

/**
 * The drawing library hangs its picture on the candles. A series of our own takes it over, which has no data and shows
 * nothing itself. The result takes that series away again.
 */
export function carryAboveAverages({ chart, candles }: PriceChart, picture: ISeriesPrimitive<Time>): () => void {
  const below = candles.getPane().getSeries().filter(isSeen).length;
  const carrier = chart.addSeries(LineSeries, { lineVisible: false });
  carrier.setSeriesOrder(below);
  candles.detachPrimitive(picture);
  carrier.attachPrimitive(picture);
  return () => chart.removeSeries(carrier);
}

/** The orders have such a carrier too, and it stays on top. */
function isSeen(series: ISeriesApi<SeriesType>): boolean {
  const options = series.options();
  return !("lineVisible" in options) || options.lineVisible;
}
