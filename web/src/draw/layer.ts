/** The drawings of one book on a chart: what the trader can do with them there, and what the page can. */

import { type ReadonlySignal, signal } from "@preact/signals";
import type { Scene } from "lightweight-charts-drawing";
import type { PriceChart } from "../chart/api.ts";
import type { Hours } from "../data/sessions.ts";
import { activeTool } from "../state.ts";
import type { Book } from "./book.ts";
import { selectByClick } from "./clicks.ts";
import type { Drawing } from "./drawing.ts";
import { inSight } from "./first_size.ts";
import { watchInterruptions } from "./interruptions.ts";
import type { Grid } from "./labels.ts";
import { createSurface } from "./manager.ts";
import { guarded, type Report } from "./report.ts";
import { createSync } from "./sync.ts";
import type { TimeAxis } from "./time_axis.ts";
import type { ToolKind } from "./tools.ts";
import { withoutOpenWords, type Writing, writingInto } from "./writing.ts";

export interface LayerOptions {
  readonly hours: () => Hours;
  readonly grid: Grid;
  readonly report: Report;
}

export interface DrawingLayer {
  readonly axis: TimeAxis;
  /** The ids of the selected drawings. */
  readonly selection: ReadonlySignal<readonly string[]>;
  /** A drawing is following the pointer. */
  readonly isMoving: ReadonlySignal<boolean>;
  /** The text that is being written, with its old words. `endWriting` is due for it. */
  readonly writing: ReadonlySignal<Drawing | null>;
  /** Take a tool, or put it away with null. */
  arm(kind: ToolKind | null): void;
  select(ids: readonly string[]): void;
  readonly startWriting: Writing["start"];
  readonly endWriting: Writing["end"];
  /** What is painted of these drawings, without the tool or the pointer. */
  paintedOf(ids: readonly string[]): Scene;
  /** Drops what the pointer is doing and the points of an unfinished drawing. False when there was nothing. */
  cancel(): boolean;
  /** The book lives on. */
  dispose(): void;
}

export function createLayer(chart: PriceChart, book: Book, { hours, grid, report }: LayerOptions): DrawingLayer {
  const surface = createSurface(chart, { hours, grid: () => grid, report });
  const { manager } = surface;
  const { tickSize } = grid;
  const isMoving = signal(false);
  const open = signal<Drawing | null>(null);
  const sync = createSync(surface, book, tickSize, (drawings) => withoutOpenWords(drawings, open.peek()));
  const writing = writingInto(open, { surface, book, sync, tickSize });

  const commit = (): void => {
    isMoving.value = false;
    if (open.peek() !== null) return;
    const isPlaced = manager.tool() !== null; // else a copy, which has its size already
    sync.record(isPlaced ? (drawing) => inSight(drawing, chart) : undefined);
  };
  const cancel = (): boolean => {
    if (surface.heldBy() === null && !surface.isPlacing()) return false;
    surface.release();
    manager.cancelPending();
    isMoving.value = false;
    sync.show();
    return true;
  };
  const arm = (kind: ToolKind | null): void => {
    cancel();
    if (kind !== null) manager.select([]);
    if (kind !== manager.tool()) manager.setTool(kind);
  };
  const putToolAway = (): boolean => {
    const wasActive = manager.tool() !== null;
    arm(null);
    return wasActive;
  };
  const finish = (): void => {
    surface.release();
    commit();
  };

  manager.on("tool", guarded(report, "changing the tool", (kind) => void (activeTool.value = kind)));
  manager.on("update", guarded(report, "moving", () => void (isMoving.value = surface.heldBy() !== null)));
  manager.on("textEdit", guarded(report, "opening a text", ({ id }) => writing.start(id)));
  manager.on("gestureEnd", guarded(report, "keeping a change", commit));
  const stopShowing = sync.onChange(() => void (cancel() || sync.show()));
  const stopWatching = watchInterruptions(chart.root, { heldBy: surface.heldBy, cancel, finish, putToolAway });
  const stopSelecting = selectByClick(chart, surface);
  return {
    axis: surface.axis,
    selection: sync.selection,
    isMoving,
    writing: open,
    arm,
    select: (ids) => manager.select(ids),
    startWriting: writing.start,
    endWriting: writing.end,
    paintedOf: surface.paintedOf,
    cancel,
    dispose() {
      stopShowing();
      stopWatching();
      stopSelecting();
      arm(null);
      writing.end(null);
      surface.dispose();
    },
  };
}
