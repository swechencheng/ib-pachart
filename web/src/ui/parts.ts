/** The large parts of the page, as the shell needs them. `main.tsx` hands over the real ones. */

import type { ComponentType } from "preact";
import type { PriceChart } from "../chart/api.ts";

export interface FiveMinuteChart extends PriceChart {
  dispose(): void;
}

export interface ShellParts {
  createFiveMinuteChart(root: HTMLElement, options: { readonly isPhone: boolean }): FiveMinuteChart;
  createSideChart(root: HTMLElement, frame: "15m" | "1h"): { dispose(): void };
  /** Shows the orders on the chart. The result takes them away again. */
  attachOrders(chart: PriceChart, options: { readonly isPhone: boolean }): () => void;
  /** The module with the drawing tools. It is large, and the first picture does not need it. */
  loadDrawings(): Promise<{ attachDrawings(chart: PriceChart): () => void }>;
  /** Everything of the panel below the clock. */
  readonly TradingPanel: ComponentType;
  /** The line below the chart of a phone, with the key that opens the panel. */
  readonly TradeBar: ComponentType;
}
