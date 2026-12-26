/**
 * A five-minute chart without a browser: 800 x 400 px, four pixels for a tick, 27700 at the upper edge, a bar every
 * nine pixels. It paints when a test asks for it, in the order in which the library does it, and tells what was drawn.
 */

import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { IChartApi, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, Time } from "lightweight-charts";
import type { PriceChart } from "../../src/chart/api.ts";
import { BarStore } from "../../src/data/bars.ts";
import type { Bar } from "../../src/data/types.ts";
import { createCanvas, type Drawn } from "./recording_canvas.ts";

export const PANE = { width: 800, height: 400 } as const;
export const AXIS = 64;
const TOP = 27_700;
const PIXELS_PER_TICK = 4;
const SPACING = 9;
const RIGHT_OFFSET = 72;

export interface AxisLabel {
  readonly text: string;
  readonly y: number;
  readonly front: string;
  readonly back: string;
}

export interface Painted {
  readonly drawn: readonly Drawn[];
  readonly labels: readonly AxisLabel[];
}

export interface FakeChart extends PriceChart {
  /** The element of the library, below `root`. */
  readonly element: HTMLElement;
  paint(ratio?: number): Painted;
  setBars(bars: readonly Bar[]): void;
  /** Moves the prices: this one is at the upper edge now. */
  setTop(ticks: number): void;
  readonly isScaleHeld: () => boolean;
  /** How many times somebody has asked for a repaint. */
  readonly wakes: () => number;
  /** How many series and paint hooks there are besides the candles. */
  readonly additions: () => number;
}

export const xOf = (indexFromEnd: number): number => PANE.width - RIGHT_OFFSET - indexFromEnd * SPACING;

/** So many bars that end at 27640; the first one starts at `first`. */
export const barsUntil = (count: number, first = 3000): readonly Bar[] =>
  Array.from({ length: count }, (_, index) => ({ time: first + index * 300, open: 27_638, high: 27_644, low: 27_634, close: 27_640 }));

export function createFakeChart(first: readonly Bar[] = barsUntil(10)): FakeChart {
  const store = new BarStore();
  store.reset(first, false);
  let [top, held, wakes] = [TOP, 0, 0];
  let hooks: readonly (() => void)[] = [];
  let series: readonly { readonly primitives: ISeriesPrimitive<Time>[] }[] = [];
  const root = document.createElement("div");
  const element = document.createElement("div");
  element.append(document.createElement("canvas"));
  root.append(element);
  document.body.append(root);

  const yOf = (ticks: number): number | null => (store.bars.length === 0 ? null : (top - ticks) * PIXELS_PER_TICK);
  const addSeries = (): unknown => {
    const primitives: ISeriesPrimitive<Time>[] = [];
    const added = {
      primitives,
      attachPrimitive: (primitive: ISeriesPrimitive<Time>) => void primitives.push(primitive),
      detachPrimitive: (primitive: ISeriesPrimitive<Time>) => void primitives.splice(primitives.indexOf(primitive), 1),
      createPriceLine: () => ({ applyOptions: () => void (wakes += 1) }),
    };
    series = [...series, added];
    return added;
  };
  // The fake has the functions that are used, not all of the library's; hence the casts.
  const chart = {
    chartElement: () => element,
    paneSize: () => PANE,
    priceScale: () => ({ width: () => AXIS }),
    addSeries,
    removeSeries: (gone: unknown) => {
      series = series.filter((item) => item !== gone);
    },
    clearCrosshairPosition: () => undefined,
    timeScale: () => ({
      timeToCoordinate: (time: number) => {
        const index = store.bars.findIndex((bar) => bar.time === time);
        return index < 0 ? null : xOf(store.bars.length - 1 - index);
      },
    }),
  } as unknown as IChartApi;

  return {
    chart,
    candles: {} as unknown as ISeriesApi<"Candlestick">,
    root,
    element,
    bars: store,
    sessions: () => [],
    yOf,
    ticksAt: (y) => (store.bars.length === 0 ? null : Math.round(top - y / PIXELS_PER_TICK)),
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
    paint(ratio = 1) {
      const primitives = series.flatMap((item) => item.primitives);
      // The library does this only while the scale follows the bars.
      if (held === 0) for (const primitive of primitives) primitive.updateAllViews?.();
      return paint(primitives, hooks, ratio);
    },
    setBars: (bars) => store.reset(bars, false),
    setTop(ticks) {
      top = ticks;
    },
    isScaleHeld: () => held > 0,
    wakes: () => wakes,
    additions: () => series.length + hooks.length,
  };
}

/** First the axis, then the layers from the bottom to the top; the hooks run in the lowest one. */
function paint(primitives: readonly ISeriesPrimitive<Time>[], hooks: readonly (() => void)[], ratio: number): Painted {
  const labels = primitives
    .flatMap((primitive) => primitive.priceAxisViews?.() ?? [])
    .filter((view) => view.visible?.() !== false && view.text() !== "")
    .map((view) => ({ text: view.text(), y: view.coordinate(), front: view.textColor(), back: view.backColor() }));
  for (const hook of hooks) hook();
  const canvas = createCanvas(PANE, ratio);
  const views = primitives.flatMap((primitive) => primitive.paneViews?.() ?? []);
  for (const layer of ["bottom", "normal", "top"] as const) drawLayer(views, layer, canvas.target);
  return { drawn: canvas.drawn, labels };
}

function drawLayer(views: readonly IPrimitivePaneView[], layer: "bottom" | "normal" | "top", target: CanvasRenderingTarget2D): void {
  for (const view of views) {
    if ((view.zOrder?.() ?? "normal") === layer) view.renderer()?.draw(target);
  }
}
