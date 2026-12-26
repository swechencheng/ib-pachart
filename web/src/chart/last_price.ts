/** The last price: a hairline behind the candles, a label on the axis and, right under it, the time until the bar closes. */

import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { ISeriesPrimitive, ISeriesPrimitiveAxisView, SeriesAttachedParameter, Time } from "lightweight-charts";
import type { Bar, BarSource } from "../data/types.ts";
import { clockText } from "../format.ts";
import { theme } from "../theme.ts";
import type { ChartCore } from "./core.ts";
import { startCountdown } from "./countdown.ts";
import { atMostEvery } from "./pace.ts";
import { paneView } from "./primitives.ts";

const SOON = 30;
const NOW = 10;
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
  readonly market: BarSource;
  readonly hasCountdown: boolean;
}

export interface LastPriceOptions extends Units {
  /** The bars on the chart. */
  readonly bars: BarSource;
  /** The newest bar of the market. When the chart has the regular hours only, it may not be on it. */
  readonly newest: () => Bar | undefined;
  /** Seconds until the bar closes; null when there is no countdown. */
  readonly left: () => number | null;
}

/** Shows the last price of `market`, the bars of all hours, until the result is called. */
export function showLastPrice(
  { candles, bars, repaint }: Pick<ChartCore, "candles" | "bars" | "repaint">,
  { market, hasCountdown, ...texts }: ShowOptions,
): () => void {
  let left: number | null = null;
  const newest = (): Bar | undefined => market.bars.at(-1);
  const primitive = createLastPrice({ ...texts, bars, newest, left: () => left });
  const refresh = (): void => {
    primitive.updateAllViews?.();
    repaint();
  };
  candles.attachPrimitive(primitive);
  refresh();
  const stopCountdown = hasCountdown
    ? startCountdown((seconds) => {
        left = seconds;
        refresh();
      })
    : undefined;
  // A price whose bar is not on the chart does not change the candles, so nothing else makes the chart paint.
  const pace = atMostEvery(CALM_MS, refresh);
  const unsubscribe = market.subscribe({
    onReset() {},
    onBars() {
      if (!isOnChart(bars.bars.at(-1), newest())) pace.ask();
    },
  });
  return () => {
    stopCountdown?.();
    unsubscribe();
    pace.cancel();
    candles.detachPrimitive(primitive);
  };
}

const isOnChart = (own: Bar | undefined, newest: Bar | undefined): boolean => own?.close === newest?.close;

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
  const { bars, newest, yOf, textOf, left } = options;
  const [own, market] = [bars.bars.at(-1), newest()];
  if (own === undefined || market === undefined) return null;
  const isOwn = isOnChart(own, market);
  const { open, close } = isOwn ? own : market;
  const y = yOf(close);
  const pane = chart.paneSize().height;
  if (y === null || y < 0 || y > pane) return null;
  const seconds = left();
  const height = chart.options().layout.fontSize * HEIGHT;
  const lowest = pane - height * (seconds === null ? 0.5 : 1.5);
  const labelY = Math.min(Math.max(y, height / 2), lowest);
  const text = textOf(close);
  return {
    y,
    price: { text, y: labelY, back: close < open ? theme.down : theme.up, front: theme.ground },
    time: seconds === null ? null : timeLabel(seconds, labelY + height, text.length),
    drawnY: (isOwn ? endOfCandle(series, bars.bars.length - 1) : null) ?? y,
  };
}

function endOfCandle(series: SeriesAttachedParameter<Time>["series"], index: number): number | null {
  const candle = series.dataByIndex(index);
  return candle !== null && "close" in candle ? series.priceToCoordinate(candle.close) : null;
}

function timeLabel(left: number, y: number, length: number): Label {
  const front = left <= NOW ? theme.alarm : left <= SOON ? theme.warn : theme.ink;
  return { text: clockText(left).padEnd(length, FIGURE_SPACE), y, back: theme.key, front };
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
