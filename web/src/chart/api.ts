/** What the order layer and the drawing layer need from the five-minute chart. */

import type { IChartApi, ISeriesApi } from "lightweight-charts";
import type { BarSource, Session } from "../data/types.ts";

export interface PriceChart {
  readonly chart: IChartApi;
  readonly candles: ISeriesApi<"Candlestick">;
  /** The positioned element around the chart. The pane starts at its top left corner; overlays are appended here. */
  readonly root: HTMLElement;
  /** The bars on the chart: all hours or regular hours only, as the trader chose. */
  readonly bars: BarSource;
  readonly sessions: () => readonly Session[];
  /** The y coordinate of a price in ticks; null while the chart is empty. */
  yOf(ticks: number): number | null;
  /** The nearest tick at a y coordinate. */
  ticksAt(y: number): number | null;
  /** Runs inside every repaint, when all coordinates are final. Write styles there, never read the layout. */
  onPaint(hook: () => void): () => void;
  /** Keep the price scale still while something is dragged; the result lets it go again. */
  holdScale(): () => void;
}
