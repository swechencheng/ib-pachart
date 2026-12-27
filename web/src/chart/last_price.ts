/** The last price: a hairline behind the candles, a label on the axis and, right under it, the time until the bar closes. */

import { effect, untracked } from "@preact/signals";
import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { ISeriesPrimitive, ISeriesPrimitiveAxisView, SeriesAttachedParameter, Time } from "lightweight-charts";
import type { Bar, BarSource } from "../data/types.ts";
import { theme } from "../theme.ts";
import type { ChartCore } from "./core.ts";
import { type Countdown, countdown } from "./countdown.ts";
import { atMostEvery } from "./pace.ts";
import { isInPane, paneView } from "./primitives.ts";

/** The library gives a label 17 px in a font of 12 px. */
const HEIGHT = 17 / 12;
/** As wide as a digit, so that the box of the time gets as wide as the one of the price. */
const FIGURE_SPACE = "\u2007";
const HALF_CLEAR = "80";
const CALM_MS = 250;

interface Units {
  readonly yOf: (ticks: number) => number | null;
  readonly textOf: (ticks: number) => string;
}

interface ShowOptions extends Units {
  /** The bars of all hours. */
  readonly market: BarSource;
  /** Those of the chosen hours, of which the bars on the chart are made. */
  readonly shown: BarSource;
  readonly hasCountdown: boolean;
}

export interface LastPriceOptions extends Units {
  /** The bars on the chart. */
  readonly bars: BarSource;
  /** The bar that ends with the last price: the newest one on the chart, or one of the market that is not on it. */
  readonly newest: () => Bar | undefined;
  /** The time until the bar closes, when it is to be shown. */
  readonly left: () => Countdown | null;
}

/** Shows the last price of `market` until the result is called. */
export function showLastPrice(
  { candles, bars, repaint }: Pick<ChartCore, "candles" | "bars" | "repaint">,
  { market, shown, hasCountdown, ...texts }: ShowOptions,
): () => void {
  /** With the regular hours only, the chart ends before the night. */
  const isOnChart = (): boolean => shown.bars.at(-1)?.time === market.bars.at(-1)?.time;
  const newest = (): Bar | undefined => (isOnChart() ? bars : market).bars.at(-1);
  const left = (): Countdown | null => (hasCountdown ? countdown.peek() : null);
  const primitive = createLastPrice({ ...texts, bars, newest, left });
  const refresh = (): void => {
    primitive.updateAllViews?.();
    repaint();
  };
  candles.attachPrimitive(primitive);
  const stopCountdown = effect(() => {
    if (hasCountdown) void countdown.value;
    untracked(refresh);
  });
  // A price whose bar is not on the chart does not change the candles, so nothing else makes the chart paint.
  const pace = atMostEvery(CALM_MS, refresh);
  const unsubscribe = market.subscribe({
    onReset() {},
    onBars() {
      if (!isOnChart()) pace.ask();
    },
  });
  return () => {
    stopCountdown();
    unsubscribe();
    pace.cancel();
    candles.detachPrimitive(primitive);
  };
}

interface Label {
  readonly text: string;
  readonly y: number;
  readonly back: string;
  readonly front: string;
}

/** What one paint shows; null while the price is not on the screen. */
interface Picture {
  readonly y: number;
  readonly price: Label;
  readonly time: Label | null;
  /** The close of the candle, which may still be on its way to the price. */
  readonly drawnY: number;
}

export function createLastPrice(options: LastPriceOptions): ISeriesPrimitive<Time> {
  let host: SeriesAttachedParameter<Time> | null = null;
  let picture: Picture | null = null;

  const drawLine = (target: CanvasRenderingTarget2D): void => {
    if (picture === null) return;
    const { y, price } = picture;
    target.useBitmapCoordinateSpace(({ context, bitmapSize, verticalPixelRatio }) => {
      context.fillStyle = price.back + HALF_CLEAR;
      context.fillRect(0, Math.round(y * verticalPixelRatio), bitmapSize.width, 1);
    });
  };
  const paneViews = [paneView("the line of the last price", "bottom", drawLine)];
  // The library moves labels that would lie on each other away from the close of the candle. Ours must not move, so
  // they are fixed. In their place two labels without a text take part: they keep the others away from the price and,
  // because the second one wants to be a trace lower, from the time under it.
  const axisViews = [
    emptyView(() => picture?.drawnY),
    emptyView(() => (picture?.time == null ? undefined : picture.drawnY + 0.01)),
    fixedView(() => picture?.time),
    fixedView(() => picture?.price), // drawn last: it covers the edge of the time
  ];

  return {
    attached: (parameter) => void (host = parameter),
    detached: () => void (host = null),
    updateAllViews: () => void (picture = host === null ? null : pictureOf(host, options)),
    paneViews: () => paneViews,
    priceAxisViews: () => axisViews,
  };
}

function pictureOf({ chart, series }: SeriesAttachedParameter<Time>, options: LastPriceOptions): Picture | null {
  const { bars, newest, yOf, textOf } = options;
  const bar = newest();
  if (bar === undefined) return null;
  const { open, close } = bar;
  const y = yOf(close);
  const pane = chart.paneSize().height;
  if (!isInPane(y, pane)) return null;
  const left = options.left();
  const height = chart.options().layout.fontSize * HEIGHT;
  const lowest = pane - height * (left === null ? 0.5 : 1.5);
  const labelY = Math.min(Math.max(y, height / 2), lowest);
  const text = textOf(close);
  return {
    y,
    price: { text, y: labelY, back: close < open ? theme.down : theme.up, front: theme.ground },
    time: left === null ? null : timeLabel(left, labelY + height, text.length),
    drawnY: (bar === bars.bars.at(-1) ? endOfCandle(series, bars.bars.length - 1) : null) ?? y,
  };
}

function endOfCandle(series: SeriesAttachedParameter<Time>["series"], index: number): number | null {
  const candle = series.dataByIndex(index);
  return candle !== null && "close" in candle ? series.priceToCoordinate(candle.close) : null;
}

function timeLabel({ text, colour }: Countdown, y: number, length: number): Label {
  return { text: text.padEnd(length, FIGURE_SPACE), y, back: theme.key, front: colour };
}

function fixedView(label: () => Label | null | undefined): ISeriesPrimitiveAxisView {
  const y = (): number => label()?.y ?? 0;
  return {
    coordinate: y,
    fixedCoordinate: y,
    text: () => label()?.text ?? "",
    textColor: () => label()?.front ?? theme.ink,
    backColor: () => label()?.back ?? theme.ground,
    visible: () => label() != null,
    tickVisible: () => false,
  };
}

function emptyView(y: () => number | undefined): ISeriesPrimitiveAxisView {
  return {
    coordinate: () => y() ?? 0,
    text: () => "",
    textColor: () => theme.ink,
    backColor: () => theme.ground,
    visible: () => y() !== undefined,
    tickVisible: () => false,
  };
}
