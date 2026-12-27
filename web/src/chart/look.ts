/** How the charts look and how they answer to the mouse and the finger. */

import {
  type AutoscaleInfo,
  type CandlestickSeriesPartialOptions,
  type ChartOptions,
  ColorType,
  CrosshairMode,
  type DeepPartial,
  type LineSeriesPartialOptions,
  LineStyle,
  type PriceFormat,
  TrackingModeExitMode,
} from "lightweight-charts";
import type { Frame } from "../data/live.ts";
import type { InstrumentInfo } from "../protocol.ts";
import { FIGURES, theme } from "../theme.ts";

export interface ChartRole {
  /** The five-minute chart; the two others are smaller and quieter. */
  readonly isMain: boolean;
  readonly isPhone: boolean;
}

export type Grid = Pick<InstrumentInfo, "tickSize" | "decimals">;

export interface Measures {
  /** How wide a candle and the gap beside it are at first, in pixels. */
  readonly spacing: number;
  /** Between the newest candle and the price axis, in pixels. The chips of position and stop lie there on wide screens. */
  readonly room: number;
}
const WIDE: Measures = { spacing: 9, room: 160 };
const SMALL: Measures = { spacing: 6, room: 24 };
/** Wide enough for a price like 28000.00 in every font we may get, so that the chart stays where it is with each symbol. */
const MAIN_AXIS_WIDTH = 68;
const SIDE_AXIS_WIDTH = 64;
/** A quiet night must not look like a storm: the chart shows at least this part of the price, 7 points of 7000. */
const LEAST_SPAN = 0.001;

export const measuresOf = ({ isMain, isPhone }: ChartRole): Measures => (isMain && !isPhone ? WIDE : SMALL);

export function chartOptions(role: ChartRole): DeepPartial<ChartOptions> {
  const { isMain, isPhone } = role;
  const { spacing, room } = measuresOf(role);
  const line = { color: theme.inkFaint, style: LineStyle.Dashed, width: 1, labelVisible: isMain, labelBackgroundColor: theme.edge } as const;
  return {
    autoSize: true,
    layout: {
      background: { type: ColorType.Solid, color: theme.ground },
      textColor: theme.inkSoft,
      fontFamily: FIGURES,
      fontSize: isMain ? 12 : 11,
      attributionLogo: isMain,
    },
    grid: { vertLines: { visible: false }, horzLines: { visible: false } },
    crosshair: { mode: CrosshairMode.Normal, vertLine: line, horzLine: line },
    rightPriceScale: {
      borderColor: theme.edge,
      entireTextOnly: true,
      minimumWidth: isMain ? MAIN_AXIS_WIDTH : SIDE_AXIS_WIDTH,
      scaleMargins: { top: 0.1, bottom: 0.08 },
    },
    handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: true },
    handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true },
    kineticScroll: { mouse: false, touch: true },
    trackingMode: { exitMode: isPhone ? TrackingModeExitMode.OnTouchEnd : TrackingModeExitMode.OnNextTap },
    hoveredSeriesOnTop: false,
    timeScale: {
      borderColor: theme.edge,
      timeVisible: true,
      secondsVisible: false,
      rightOffset: room / spacing,
      barSpacing: spacing,
      minBarSpacing: 1,
      // The wheel zooms, it must not push the newest bar out of the chart.
      rightBarStaysOnScroll: true,
      tickMarkMaxCharacterLength: 6,
    },
  };
}

export function priceFormat({ tickSize, decimals }: Grid): PriceFormat {
  return { type: "price", precision: decimals, minMove: tickSize };
}

export const candleOptions: CandlestickSeriesPartialOptions = {
  upColor: theme.up,
  downColor: theme.down,
  wickUpColor: theme.up,
  wickDownColor: theme.down,
  borderVisible: false,
  // The library would label the last bar that is visible, not the last price.
  lastValueVisible: false,
  priceLineVisible: false,
  autoscaleInfoProvider: withLeastSpan,
};

function withLeastSpan(original: () => AutoscaleInfo | null): AutoscaleInfo | null {
  const info = original();
  if (info?.priceRange == null) return info;
  const { minValue, maxValue } = info.priceRange;
  const missing = maxValue * LEAST_SPAN - (maxValue - minValue);
  if (missing <= 0) return info;
  return { ...info, priceRange: { minValue: minValue - missing / 2, maxValue: maxValue + missing / 2 } };
}

const AVERAGES: Readonly<Record<Frame, Pick<LineSeriesPartialOptions, "color" | "lineStyle">>> = {
  "5m": { color: theme.ema5m, lineStyle: LineStyle.Solid },
  "15m": { color: theme.ema15m, lineStyle: LineStyle.Solid },
  "1h": { color: theme.ema1h, lineStyle: LineStyle.LargeDashed },
};

/** `isOwn`: the average of the chart's own bars. Those of longer charts are thinner and never squeeze the candles. */
export function averageOptions(frame: Frame, isOwn: boolean): LineSeriesPartialOptions {
  return {
    ...AVERAGES[frame],
    lineWidth: isOwn ? 2 : 1,
    lastValueVisible: false,
    priceLineVisible: false,
    crosshairMarkerVisible: false,
    ...(isOwn ? {} : { autoscaleInfoProvider: () => null }),
  };
}
