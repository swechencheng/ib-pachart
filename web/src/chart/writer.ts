/** Puts the bars of the page into the series of a chart. Here, and only here, their ticks become prices. */

import type { CandlestickData, IChartApi, ISeriesApi, LineData, UTCTimestamp } from "lightweight-charts";
import type { LineValues } from "../data/averages.ts";
import { indexAt } from "../data/bars.ts";
import type { Bar } from "../data/types.ts";
import { atMostEvery } from "./pace.ts";
import type { WindowBars } from "./window.ts";

/** An average moves by a tenth of what the price moves, so its end need not follow every tick. */
const AVERAGES_EVERY_MS = 250;
/** Each bar that is written costs as much as reading the whole series. For more than these a new list is cheaper. */
const FEW_BARS = 4;

export interface WriterOptions {
  readonly chart: IChartApi;
  readonly bars: WindowBars;
  readonly candles: ISeriesApi<"Candlestick">;
  /** `values` count from the first bar of the source, not of the window. */
  readonly lines: readonly { readonly series: ISeriesApi<"Line">; readonly values: LineValues }[];
  readonly tickSize: () => number;
}

export interface SeriesWriter {
  /** Whether all bars of the chart have kept their places. */
  isInPlace(): boolean;
  /** Writes what has changed from this index on. The close of the newest bar is drawn at `close`. */
  write(from: number, close: number): void;
  /** Other bars altogether, or the same series after a reconnect: then the picture stays where it is. */
  reset(keepView: boolean): void;
  dispose(): void;
}

export function createSeriesWriter({ chart, bars, candles, lines, tickSize }: WriterOptions): SeriesWriter {
  let held: readonly Bar[] = [];
  /** A new bar that still waits for its candle is left to `add`. */
  const averages = atMostEvery(AVERAGES_EVERY_MS, () => {
    if (bars.bars.length === held.length) addPoints(held.length - 1);
  });

  const candleOf = (bar: Bar, close: number): CandlestickData<UTCTimestamp> => {
    const size = tickSize();
    return { time: timeOf(bar), open: bar.open * size, high: bar.high * size, low: bar.low * size, close: close * size };
  };
  const candlesFrom = (from: number, close: number): CandlestickData<UTCTimestamp>[] =>
    bars.bars.slice(from).map((bar, index, all) => candleOf(bar, index === all.length - 1 ? close : bar.close));
  const pointsFrom = (values: LineValues, from: number): LineData<UTCTimestamp>[] =>
    bars.bars.slice(from).flatMap((bar, index) => {
      const value = values.at(bars.start + from + index);
      return value === null ? [] : [{ time: timeOf(bar), value: value * tickSize() }];
    });

  /** Before the newest bar of the chart the library changes nothing unless it is told that this is meant. */
  const isPast = (time: UTCTimestamp): boolean => time < (held.at(-1)?.time ?? 0);

  /** The candles go first: a point at a time without a candle makes an empty place. */
  function addPoints(from: number): void {
    for (const { series, values } of lines) for (const point of pointsFrom(values, from)) series.update(point, isPast(point.time));
  }

  const replace = (close: number): void => {
    averages.cancel();
    candles.setData(candlesFrom(0, close));
    for (const { series, values } of lines) series.setData(pointsFrom(values, 0));
    held = bars.bars;
  };

  const add = (from: number, close: number): void => {
    for (const candle of candlesFrom(from, close)) candles.update(candle, isPast(candle.time));
    const isTick = bars.bars.length === held.length && from === held.length - 1;
    if (isTick) averages.ask();
    else {
      averages.cancel();
      addPoints(from);
    }
    held = bars.bars;
  };

  const isInPlace = (): boolean => bars.bars[held.length - 1]?.time === held.at(-1)?.time;

  return {
    isInPlace,
    write(changed, close) {
      // The newest bar of the chart always: it must not keep a close that was still gliding when it ended.
      const from = Math.max(0, Math.min(changed, held.length - 1));
      if (isInPlace() && bars.bars.length - from <= FEW_BARS) add(from, close);
      else withStillPicture(chart, held, bars, () => replace(close));
    },
    reset(keepView) {
      const close = bars.bars.at(-1)?.close ?? 0;
      if (keepView) withStillPicture(chart, held, bars, () => replace(close));
      else replace(close);
    },
    dispose: averages.cancel,
  };
}

/** The library has an own type for the number of seconds that we use everywhere. */
function timeOf(bar: Bar): UTCTimestamp {
  return bar.time as UTCTimestamp;
}

/** Whether the newest bar is in the picture. Then the library keeps it at its place while bars are added. */
export function isFollowing(chart: IChartApi): boolean {
  return chart.timeScale().scrollPosition() > -1;
}

/**
 * Exchanges all bars. The library measures the place of the picture from the newest bar and copes with bars that are
 * added at one end. Bars that come in between would shift what a trader looks at in the past: put the bar at the right
 * edge back to where it was. Nothing is done when it is there already, because that would disturb a drag.
 */
function withStillPicture(chart: IChartApi, held: readonly Bar[], bars: WindowBars, exchange: () => void): void {
  const timeScale = chart.timeScale();
  const edge = held.length - 1 + timeScale.scrollPosition();
  const anchor = isFollowing(chart) ? undefined : held[Math.floor(edge)];
  exchange();
  if (anchor === undefined) return;
  const position = indexAt(bars.bars, anchor.time) + (edge % 1) - (bars.bars.length - 1);
  if (Math.abs(position - timeScale.scrollPosition()) > 0.01) timeScale.scrollToPosition(position, false);
}
