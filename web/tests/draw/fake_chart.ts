/**
 * A five-minute chart without a canvas. Its scales count like those of lightweight-charts, so the drawing library
 * can work on it in happy-dom. A bar is 10 px wide, a point 8 px high.
 */

import type { IChartApi, ISeriesApi, ISeriesPrimitive, SeriesType } from "lightweight-charts";
import type { PriceChart } from "../../src/chart/api.ts";
import { Listeners } from "../../src/data/bars.ts";
import { BAR_SECONDS, type Bar, type Session } from "../../src/data/types.ts";

export const SPACING = 10;
export const PANE = { width: 800, height: 400 } as const;
export const TICK = 0.25;
const RIGHT_OFFSET = 8;
const PIXELS_PER_POINT = 8;
/** The price at the upper edge of the pane. */
const TOP = 6925;

export interface FakeChart extends PriceChart {
  /** Other bars; `onChart` of them, the newest, are on the chart already. */
  setBars(bars: readonly Bar[], onChart?: number): void;
  setSessions(sessions: readonly Session[]): void;
  /** One more series, on top of the others. */
  addLine(options: { readonly lineVisible: boolean }): ISeriesApi<SeriesType>;
  /** The series, lowest first. */
  readonly series: readonly ISeriesApi<SeriesType>[];
  /** What the series carry, in the order of painting. */
  readonly primitives: readonly ISeriesPrimitive[];
  /** The chart scrolls and zooms by itself. */
  readonly isFree: () => boolean;
  /** Move the prices by so many pixels, as a new high does. */
  scrollPrices(pixels: number): void;
  repaint(): void;
  /** How many times a primitive asked for a repaint. */
  readonly asked: () => number;
  readonly isScaleHeld: () => boolean;
}

export const barAt = (time: number, close = 27_640): Bar => ({
  time,
  open: close - 4,
  high: close + 6,
  low: close - 10,
  close,
});

/** So many bars without a break from `first` on. */
export const barsFrom = (first: number, count: number): readonly Bar[] =>
  Array.from({ length: count }, (_, index) => barAt(first + index * BAR_SECONDS));

export function createFakeChart(bars: readonly Bar[] = [], sessions: readonly Session[] = []): FakeChart {
  let [shown, onChart, table]: [readonly Bar[], number, readonly Session[]] = [bars, bars.length, sessions];
  let [shift, asked, held] = [0, 0, 0];
  let options = { handleScroll: true as unknown, handleScale: true as unknown };
  let hooks: readonly (() => void)[] = [];
  let stack: readonly { readonly api: ISeriesApi<SeriesType>; readonly carried: ReadonlySet<ISeriesPrimitive> }[] = [];
  const listeners = new Listeners();
  const root = document.createElement("div");
  const element = document.createElement("div");
  const pane = document.createElement("canvas");
  element.append(pane);
  root.append(element);
  document.body.append(root);

  const times = (): readonly number[] => shown.slice(shown.length - onChart).map((bar) => bar.time);
  const xOf = (index: number): number =>
    PANE.width - (onChart - 1 + RIGHT_OFFSET - index + 0.5) * SPACING - 1;
  const priceToCoordinate = (price: number): number => (TOP - price) * PIXELS_PER_POINT + shift;
  const coordinateToPrice = (y: number): number => TOP - (y - shift) / PIXELS_PER_POINT;
  const timeScale = {
    logicalToCoordinate: (index: number) => (onChart === 0 ? null : Number.isInteger(index) ? xOf(index) : 0),
    coordinateToLogical: (x: number) =>
      onChart === 0 ? null : Math.ceil(onChart - 1 + RIGHT_OFFSET - (PANE.width - 1 - x) / SPACING),
    timeToIndex: (time: number, isNearest = false) => {
      const at = times().findIndex((item) => item >= time);
      if (at >= 0 && (times()[at] === time || isNearest)) return at;
      return isNearest && onChart > 0 ? onChart - 1 : null;
    },
    getVisibleRange: () => null,
    getVisibleLogicalRange: () => ({ from: onChart - 1 + RIGHT_OFFSET - PANE.width / SPACING, to: onChart + RIGHT_OFFSET }),
    height: () => 26,
    width: () => PANE.width,
  };
  const addSeries = (options: object, more: object = {}): ISeriesApi<SeriesType> => {
    const carried = new Set<ISeriesPrimitive>();
    const api = {
      attachPrimitive: (primitive: ISeriesPrimitive) => {
        carried.add(primitive);
        primitive.attached?.({ requestUpdate: () => void (asked += 1) } as never);
      },
      detachPrimitive: (primitive: ISeriesPrimitive) => {
        carried.delete(primitive);
        primitive.detached?.();
      },
      options: () => options,
      setSeriesOrder: (order: number) => {
        const own = stack.filter((item) => item.api === api);
        const others = stack.filter((item) => item.api !== api);
        stack = [...others.slice(0, order), ...own, ...others.slice(order)];
      },
      ...more,
    } as unknown as ISeriesApi<SeriesType>;
    stack = [...stack, { api, carried }];
    return api;
  };
  // The fake has the functions that are used, not all of the library's; hence the casts.
  const chart = {
    chartElement: () => element,
    timeScale: () => timeScale,
    priceScale: () => ({ width: () => 0 }),
    paneSize: () => PANE,
    options: () => ({
      ...options,
      layout: { fontFamily: "sans-serif", fontSize: 12, background: { type: "solid", color: "#000000" } },
      localization: {},
    }),
    applyOptions: (changed: object) => {
      options = { ...options, ...changed };
    },
    addSeries: (_: unknown, lineOptions: object) => addSeries({ lineVisible: true, ...lineOptions }),
    removeSeries: (api: unknown) => {
      stack = stack.filter((item) => item.api !== api);
    },
  } as unknown as IChartApi;
  const candles = addSeries(
    { priceFormat: { type: "price", precision: 2, minMove: TICK } },
    {
      getPane: () => ({ paneIndex: () => 0, getHTMLElement: () => element, getSeries: () => stack.map(({ api }) => api) }),
      priceFormatter: () => ({ format: (price: number) => price.toFixed(2) }),
      priceToCoordinate: (price: number) => (onChart === 0 ? null : priceToCoordinate(price)),
      coordinateToPrice: (y: number) => (onChart === 0 ? null : coordinateToPrice(y)),
      priceScale: () => ({ options: () => ({ mode: 0 }) }),
      data: () => [],
    },
  ) as ISeriesApi<"Candlestick">;

  return {
    chart,
    candles,
    root,
    bars: {
      get bars() {
        return shown;
      },
      subscribe: (listener) => listeners.add(listener),
    },
    sessions: () => table,
    yOf: (ticks) => (onChart === 0 ? null : priceToCoordinate(ticks * TICK)),
    ticksAt: (y) => (onChart === 0 ? null : Math.round(coordinateToPrice(y) / TICK)),
    onPaint(hook) {
      hooks = [...hooks, hook];
      return () => {
        hooks = hooks.filter((item) => item !== hook);
      };
    },
    holdScale() {
      held += 1;
      return () => {
        held -= 1;
      };
    },
    setBars(next, count = next.length) {
      [shown, onChart] = [next, count];
      listeners.reset(false);
    },
    setSessions(next) {
      table = next;
    },
    addLine: (lineOptions) => addSeries(lineOptions),
    get series() {
      return stack.map(({ api }) => api);
    },
    get primitives() {
      return stack.flatMap(({ carried }) => [...carried]);
    },
    isFree: () => options.handleScroll !== false && options.handleScale !== false,
    scrollPrices(pixels) {
      shift += pixels;
    },
    repaint() {
      for (const hook of hooks) hook();
    },
    asked: () => asked,
    isScaleHeld: () => held > 0,
  };
}
