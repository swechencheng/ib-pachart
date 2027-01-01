/** Puts the bars of the page into the series of a chart. Here, and only here, their ticks become prices. */

import type { CandlestickData, ISeriesApi, LineData, UTCTimestamp, WhitespaceData } from "lightweight-charts";
import type { LineValues } from "../data/averages.ts";
import type { Bar } from "../data/types.ts";
import { atMostEvery } from "./pace.ts";
import type { View } from "./view.ts";
import type { WindowBars } from "./window.ts";

/** An average moves by a tenth of what the price moves, so its end need not follow every tick. */
const AVERAGES_EVERY_MS = 250;
/** Each bar that is written costs as much as reading the whole series. For more than these a new list is cheaper. */
const FEW_BARS = 4;

export interface WriterOptions {
  readonly view: View;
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

export function createSeriesWriter({ view, bars, candles, lines, tickSize }: WriterOptions): SeriesWriter {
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
  /** A bar without a point gets an empty one, which takes away the point that it had as the newest bar. */
  const pointsFrom = (values: LineValues, from: number): (LineData<UTCTimestamp> | WhitespaceData<UTCTimestamp>)[] =>
    bars.bars.slice(from).map((bar, index) => {
      const value = values.at(bars.start + from + index);
      return value === null ? { time: timeOf(bar) } : { time: timeOf(bar), value: value * tickSize() };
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
      const isShort = isInPlace() && bars.bars.length - from <= FEW_BARS;
      view.hold(held, bars.bars, () => (isShort ? add(from, close) : replace(close)));
    },
    reset(keepView) {
      const close = bars.bars.at(-1)?.close ?? 0;
      if (keepView) view.hold(held, bars.bars, () => replace(close));
      else replace(close);
    },
    dispose: averages.cancel,
  };
}

/** The library has an own type for the number of seconds that we use everywhere. */
function timeOf(bar: Bar): UTCTimestamp {
  return bar.time as UTCTimestamp;
}
