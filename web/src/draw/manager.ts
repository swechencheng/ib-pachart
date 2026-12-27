/**
 * The manager of the drawing library with the habits of this page: the calendar of the exchange, the trader's keys,
 * our looks. The library has no options for most of that, so some of its private members are replaced. They were
 * reviewed in one release, see REVIEWED_VERSION.
 */

import type { ISeriesPrimitive, Time, UTCTimestamp } from "lightweight-charts";
import {
  type Coords,
  type DataPoint,
  type Drawing as LibraryDrawing,
  DrawingManager,
  type HitResult,
  hitTestKind,
  type Pt,
  pickTopmostHit,
  type Scene,
  setDefaultStyleOverride,
} from "lightweight-charts-drawing";
import type { PriceChart } from "../chart/api.ts";
import type { Hours } from "../data/sessions.ts";
import { theme } from "../theme.ts";
import { carryAboveAverages } from "./carrier.ts";
import { dress } from "./dress.ts";
import { type Grid, labelText } from "./labels.ts";
import { libraryStyle } from "./library.ts";
import { lookFor } from "./looks.ts";
import { type PaneSize, paintDrawings, project } from "./painter.ts";
import type { Report } from "./report.ts";
import { createTimeAxis, type TimeAxis } from "./time_axis.ts";
import { findTool } from "./tools.ts";

/** Before another release is installed, read its manager again. A test compares this with what is installed. */
export const REVIEWED_VERSION = "0.12.2";

/** Private in the types of the library only. */
interface Internals {
  readonly coords: Coords;
  readonly primitive: ISeriesPrimitive<Time> & { readonly view: { zOrder: () => "bottom" | "normal" | "top" } };
  /** What takes the listeners of the running gesture away. */
  readonly gestureOff: readonly (() => void)[];
  /** The points of an unfinished drawing. */
  readonly pending: readonly DataPoint[];
  readonly cursor: Pt | null;
  /** The chart's own settings while it is locked, else null. */
  readonly savedScroll: unknown;
  readonly cancelTap: (() => void) | null;
  hovered: { readonly id: string; readonly anchor: number } | null;
  hoverCursor: string | null;
  ptrShift: boolean;
  ptrCtrl: boolean;
  pointerMods: (event: PointerEvent) => void;
  dataAt: (place: Pt) => DataPoint | null;
  holdChart: (event: PointerEvent) => void;
  releaseChart: (isForced?: boolean) => void;
  aimAt(place: Pt): Pt;
  previewScene(width: number, height: number): Scene | null;
  hitTopmost(place: Pt, isTouch: boolean, isFinger: boolean): { readonly drawing: LibraryDrawing; readonly mode: HitResult } | null;
  /** A press without a tool in the hand. */
  selectionDown: (event: PointerEvent, place: Pt) => void;
  endGesture(): void;
}

export const PRIVATE_MEMBERS = [
  "coords",
  "primitive",
  "gestureOff",
  "pending",
  "cursor",
  "savedScroll",
  "cancelTap",
  "hovered",
  "hoverCursor",
  "ptrShift",
  "ptrCtrl",
  "pointerMods",
  "dataAt",
  "holdChart",
  "releaseChart",
  "aimAt",
  "previewScene",
  "hitTopmost",
  "selectionDown",
  "endGesture",
] as const satisfies readonly (keyof Internals)[];

export interface SurfaceOptions {
  readonly hours: () => Hours;
  readonly grid: () => Grid;
  readonly report: Report;
}

/** The drawings on one chart. Its callbacks must not throw, see report.ts. */
export interface Surface {
  readonly manager: DrawingManager;
  /** Converts between times and places on the chart. */
  readonly axis: TimeAxis;
  /** The pointer that moves or places a drawing; null while the chart is free. */
  heldBy(): number | null;
  /** Some points of a new drawing are set, but not all. */
  isPlacing(): boolean;
  /** Take the pointer away from the library, without an event. The drawings stay as they are shown. */
  release(): void;
  /** After the drawing under the pointer was removed or replaced. */
  forgetHover(): void;
  /** What is painted of these drawings, without the tool or the pointer. */
  paintedOf(ids: readonly string[]): Scene;
  /** The id of the topmost drawing with a line or a filled area there. */
  drawingAt(place: Pt): string | null;
  dispose(): void;
}

/** A finger covers more than a mouse pointer; in pixels. */
const TOUCH_TOLERANCE = 16;
const RING_RADIUS = 5;
const NO_POINTER = { isSelected: false, hoveredHandle: -1 } as const;

export function createSurface(chart: PriceChart, { hours, grid, report }: SurfaceOptions): Surface {
  const axis = createTimeAxis(chart, hours);
  const manager = new DrawingManager(chart.chart, chart.candles, {
    keyboard: false,
    magnet: "off",
    magnetSource: (time) => pricesNear(axis, Number(time), grid()),
    clampToPane: true,
    stayInDrawingMode: false,
    touchHitTolerance: TOUCH_TOLERANCE,
    bars: () => [],
    // The library measures texts in this font, so they have to be painted in it as well.
    fontFamily: getComputedStyle(document.body).fontFamily,
    formatLabel: (label) => labelText(label, grid()),
  });
  const inner = manager as unknown as Internals;
  useCalendar(inner, axis, grid);
  countBarsInChannels(manager, inner, axis);
  usePageKeys(inner);
  leaveOtherPresses(manager, inner);
  usePagePainter(manager, inner, grid, report);
  const stopCarrying = carryAboveAverages(chart, inner.primitive);
  const heldBy = watchHold(chart, inner);
  setDefaultStyleOverride((kind) => {
    const tool = findTool(kind);
    return tool === null ? undefined : libraryStyle(tool.kind, lookFor(tool.kind));
  });

  const release = (): void => {
    inner.cancelTap?.();
    const listeners = [...inner.gestureOff]; // each call takes its own entry out of the list
    for (const takeAway of listeners) takeAway();
    inner.endGesture();
    inner.releaseChart(true);
  };
  return {
    manager,
    axis,
    heldBy,
    isPlacing: () => inner.pending.length > 0,
    release,
    forgetHover() {
      inner.hovered = null;
      inner.hoverCursor = null;
      manager.redraw();
    },
    paintedOf(ids) {
      const drawings = manager.drawings().filter(({ id }) => ids.includes(id));
      const state = { drawings, selection: ids, hovered: null, isArmed: false };
      return paintDrawings(state, chart.chart.paneSize(), { coords: inner.coords, grid: grid(), report });
    },
    drawingAt(place) {
      const { width, height } = chart.chart.paneSize();
      if (place.x > width || place.y > height) return null; // on an axis
      const top = pickTopmostHit(manager.drawings(), (drawing) => {
        const points = project(drawing, inner.coords);
        return points === null ? null : hitTestKind(drawing, points, place, width, height, inner.coords);
      });
      return top?.item.id ?? null;
    },
    dispose() {
      release();
      manager.destroy();
      stopCarrying();
      setDefaultStyleOverride(() => undefined);
    },
  };
}

/** What the magnet pulls to. To the right of the last bar its prices count, and the point stays at its own time. */
function pricesNear(axis: TimeAxis, time: number, { tickSize }: Grid): { time: UTCTimestamp; values: number[] } | null {
  const bar = axis.barNear(time);
  if (bar === null) return null;
  const values = [bar.open, bar.high, bar.low, bar.close].map((ticks) => ticks * tickSize);
  return { time: time as UTCTimestamp, values };
}

function useCalendar(inner: Internals, axis: TimeAxis, grid: () => Grid): void {
  const ours: Partial<Coords> = {
    timeToX: (time) => axis.xOf(Number(time)),
    xToTime: (x) => axis.timeAt(x) as UTCTimestamp | null,
    timeToBarIndex: (time) => axis.indexOf(Number(time)),
    barIndexToTime: (index) => axis.timeOf(index) as UTCTimestamp | null,
    pipSize: () => grid().tickSize,
  };
  Object.assign(inner.coords, ours);
}

/** The library finds the height of a new channel along the clock, which goes wrong over a break. Here bars count. */
function countBarsInChannels(manager: DrawingManager, inner: Internals, axis: TimeAxis): void {
  const dataAt = inner.dataAt.bind(inner);
  inner.dataAt = (place) => {
    const point = dataAt(place);
    const [start, end] = inner.pending;
    if (point === null || start === undefined || end === undefined || manager.tool() !== "parallel-channel") return point;
    const [first, last, here] = [start, end, point].map(({ time }) => axis.indexOf(Number(time)) ?? 0);
    if (first === undefined || last === undefined || here === undefined || first === last) return point;
    const onFirstLine = start.price + ((end.price - start.price) * (here - first)) / (last - first);
    return { time: start.time, price: start.price + point.price - onFirstLine };
  };
}

/** Shift is the magnet and Alt keeps 45 degrees. The library has Control and Shift for that. */
function usePageKeys(inner: Internals): void {
  inner.pointerMods = ({ shiftKey, altKey }) => {
    inner.ptrCtrl = shiftKey;
    inner.ptrShift = altKey;
  };
}

/**
 * Only a handle and what is selected follow the pointer. The library keeps every press on a drawing, also one that
 * merely selects it or meets a locked one, and the chart would not scroll from there. Here the chart gets such a
 * press, and clicks.ts selects the drawing when it was a click.
 */
function leaveOtherPresses(manager: DrawingManager, inner: Internals): void {
  const selectionDown = inner.selectionDown.bind(inner);
  inner.selectionDown = (event, place) => {
    const isMouse = event.pointerType === "mouse";
    const hit = inner.hitTopmost(place, event.pointerType === "touch", !isMouse);
    const isSelected = hit !== null && manager.selection().includes(hit.drawing.id);
    const isLocked = hit?.drawing.locked === true;
    if (isSelected && isLocked) return;
    // For a finger the library does as we want: a swipe scrolls, a tap selects.
    const isPassed = isMouse && hit !== null && !isSelected && (isLocked || hit.mode.hit === "body");
    if (!isPassed) selectionDown(event, place);
    else if (!event.metaKey && !event.ctrlKey) manager.select([]);
  };
}

function usePagePainter(manager: DrawingManager, inner: Internals, grid: () => Grid, report: Report): void {
  // Below the crosshair: when only that moves, no drawing is painted again.
  inner.primitive.view.zOrder = () => "normal";
  manager.axisViews = () => ({ price: [], time: [] });
  manager.scenes = (width, height) => {
    const state = {
      drawings: manager.drawings(),
      selection: manager.selection(),
      hovered: inner.hovered,
      isArmed: manager.tool() !== null,
    };
    const drawings = paintDrawings(state, { width, height }, { coords: inner.coords, grid: grid(), report });
    const unfinished = paintUnfinished(manager, inner, { width, height }, report);
    return [{ scene: [...drawings, ...unfinished], selected: false, hoveredAnchor: -1 }];
  };
}

/** The drawing that is being placed, and with the magnet a ring where the next point goes. */
function paintUnfinished(manager: DrawingManager, inner: Internals, { width, height }: PaneSize, report: Report): Scene {
  if (manager.tool() === null || inner.cursor === null) return [];
  try {
    const preview = dress(inner.previewScene(width, height) ?? [], { ...NO_POINTER, pixelRatio: devicePixelRatio });
    if (!inner.ptrCtrl) return preview;
    const { x, y } = inner.aimAt(inner.cursor);
    return [...preview, { t: "circle", cx: x, cy: y, r: RING_RADIUS, fill: "none", stroke: theme.ink, strokeWidth: 1.5 }];
  } catch (error) {
    report("painting an unfinished drawing", error);
    return [];
  }
}

/** While the library has the pointer the price scale stands still too. Tells which pointer that is. */
function watchHold(chart: PriceChart, inner: Internals): () => number | null {
  let hold: { readonly pointer: number; readonly letScaleGo: () => void } | null = null;
  const holdChart = inner.holdChart.bind(inner);
  const releaseChart = inner.releaseChart.bind(inner);
  inner.holdChart = (event) => {
    holdChart(event);
    hold ??= { pointer: event.pointerId, letScaleGo: chart.holdScale() };
  };
  inner.releaseChart = (isForced) => {
    releaseChart(isForced);
    if (inner.savedScroll !== null) return; // it waits for another finger
    hold?.letScaleGo();
    hold = null;
  };
  return () => hold?.pointer ?? null;
}
