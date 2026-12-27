/** What all three charts have in common: candles, averages and the way the bars get into them. */

import { CandlestickSeries, type IChartApi, type ISeriesApi, LineSeries } from "lightweight-charts";
import type { LineValues } from "../data/averages.ts";
import type { Frame } from "../data/live.ts";
import type { BarSource } from "../data/types.ts";
import { createLocalChart } from "./create.ts";
import { createFeed } from "./feed.ts";
import { createGlide } from "./glide.ts";
import { loadOlderBars } from "./history.ts";
import { averageOptions, candleOptions, type ChartRole, type Grid, measuresOf, priceFormat } from "./look.ts";
import { atMostEvery, everyFrame } from "./pace.ts";
import { createPaintHooks } from "./paint_hooks.ts";
import { isInPane } from "./primitives.ts";
import { createView, isFollowing } from "./view.ts";
import { WindowBars } from "./window.ts";
import { createSeriesWriter } from "./writer.ts";
import { zoomAboutNewest } from "./zoom.ts";

/** The longer charts need not move with every tick. */
const CALM_MS = 250;
/** On a narrow chart the candles matter more than the chips beside them: a part of the pane. */
const MOST_ROOM = 1 / 3;

export interface CoreOptions {
  readonly role: ChartRole;
  readonly source: BarSource;
  /** How many bars the chart has at first. */
  readonly size: number;
  readonly averages: readonly { readonly frame: Frame; readonly values: LineValues; readonly isOwn: boolean }[];
  readonly grid: () => Grid;
}

export interface ChartCore {
  readonly chart: IChartApi;
  readonly candles: ISeriesApi<"Candlestick">;
  readonly bars: WindowBars;
  /** Paints in the next frame, although nothing in the series has changed. */
  repaint(): void;
  onPaint(hook: () => void): () => void;
  /** Whether the newest bar is in the picture, and the price too. */
  isLatestShown(): boolean;
  /** Back to the newest bar. */
  showLatest(): void;
  dispose(): void;
}

export function createCore(canvas: HTMLElement, { role, source, size, averages, grid }: CoreOptions): ChartCore {
  const { chart, dispose } = createLocalChart(canvas, role);
  const bars = new WindowBars(source, size);
  // The candles come first: the axis arranges its labels around the first series.
  const candles = chart.addSeries(CandlestickSeries, { ...candleOptions, priceFormat: priceFormat(grid()) });
  const lines = averages.map(({ frame, values, isOwn }) => ({ values, series: chart.addSeries(LineSeries, averageOptions(frame, isOwn)) }));
  const hooks = createPaintHooks();
  candles.attachPrimitive(hooks.primitive);
  const view = createView(chart, hooks.add);
  const writer = createSeriesWriter({ view, bars, candles, lines, tickSize: () => grid().tickSize });

  const isPriceShown = (): boolean => {
    const newest = bars.bars.at(-1);
    if (newest === undefined || candles.priceScale().options().autoScale) return true;
    return isInPane(candles.priceToCoordinate(newest.close * grid().tickSize), chart.paneSize().height);
  };
  const showLatest = (): void => {
    // A scale that was set by hand stays, unless it does not show the price.
    if (!isPriceShown()) candles.priceScale().setAutoScale(true);
    const { room } = measuresOf(role);
    const { width } = chart.paneSize(); // 0 before the page has been laid out
    view.scrollTo((width > 0 ? Math.min(room, width * MOST_ROOM) : room) / chart.timeScale().options().barSpacing);
  };
  const repaint = repainterOf(candles);
  const stillness = matchMedia("(prefers-reduced-motion: reduce)");
  const feed = createFeed({
    bars,
    writer,
    glide: createGlide({ isOff: () => !role.isMain || stillness.matches || !isFollowing(chart), pixels: pixelsOf(candles, grid) }),
    pace: role.isMain ? (run) => everyFrame(run, repaint) : (run) => atMostEvery(CALM_MS, run),
    onReset(keepView) {
      candles.applyOptions({ priceFormat: priceFormat(grid()) });
      if (keepView) return;
      candles.priceScale().setAutoScale(true);
      showLatest();
    },
  });
  hooks.add(feed.painted);
  showLatest();
  const stopLoading = loadOlderBars(chart, bars);
  const stopZooming = zoomAboutNewest(chart, hooks.add);

  return {
    chart,
    candles,
    bars,
    repaint,
    onPaint: hooks.add,
    isLatestShown: () => isFollowing(chart) && isPriceShown(),
    showLatest,
    dispose() {
      stopLoading();
      stopZooming();
      feed.dispose();
      bars.dispose();
      dispose();
    },
  };
}

/** The distance of two prices on the screen in physical pixels. */
function pixelsOf(candles: ISeriesApi<"Candlestick">, grid: () => Grid): (from: number, to: number) => number {
  return (from, to) => {
    const { tickSize } = grid();
    const [a, b] = [candles.priceToCoordinate(from * tickSize), candles.priceToCoordinate(to * tickSize)];
    return a === null || b === null ? 0 : Math.abs(a - b) * devicePixelRatio;
  };
}

/** Of all functions of the library that lead to a paint, a change of a price line does the least besides. */
function repainterOf(candles: ISeriesApi<"Candlestick">): () => void {
  const line = candles.createPriceLine({ price: 0, lineVisible: false, axisLabelVisible: false });
  return () => line.applyOptions({});
}
