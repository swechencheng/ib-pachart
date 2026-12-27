/** The drawings of one book on a chart: what the trader can do with them there, and what the page can. */

import type { ReadonlySignal } from "@preact/signals";
import type { Scene } from "lightweight-charts-drawing";
import type { PriceChart } from "../chart/api.ts";
import type { Hours } from "../data/sessions.ts";
import { activeTool } from "../state.ts";
import type { Book } from "./book.ts";
import { selectByClick } from "./clicks.ts";
import type { Drawing } from "./drawing.ts";
import { createGestures, type Gestures } from "./gestures.ts";
import { watchInterruptions } from "./interruptions.ts";
import type { Grid } from "./labels.ts";
import { createSurface } from "./manager.ts";
import { guarded, type Report } from "./report.ts";
import { createSync } from "./sync.ts";
import type { TimeAxis } from "./time_axis.ts";
import { createOpenText, withoutOpenWords, type Writing, writingInto } from "./writing.ts";

export interface LayerOptions {
  readonly hours: () => Hours;
  readonly grid: Grid;
  readonly report: Report;
}

export interface DrawingLayer {
  readonly axis: TimeAxis;
  /** The ids of the selected drawings. */
  readonly selection: ReadonlySignal<readonly string[]>;
  readonly isMoving: Gestures["isMoving"];
  /** The text that is being written, with its old words. `endWriting` is due for it. */
  readonly writing: ReadonlySignal<Drawing | null>;
  readonly arm: Gestures["arm"];
  readonly cancel: Gestures["cancel"];
  select(ids: readonly string[]): void;
  readonly startWriting: Writing["start"];
  readonly endWriting: Writing["end"];
  /** What is painted of these drawings, without the tool or the pointer. */
  paintedOf(ids: readonly string[]): Scene;
  /** The book lives on. */
  dispose(): void;
}

export function createLayer(chart: PriceChart, book: Book, { hours, grid, report }: LayerOptions): DrawingLayer {
  const surface = createSurface(chart, { hours, grid: () => grid, report });
  const { manager } = surface;
  const { tickSize } = grid;
  const open = createOpenText(book);
  const sync = createSync(surface, book, tickSize, (drawings) => withoutOpenWords(drawings, open.now.peek()));
  const writing = writingInto(open, { surface, book, sync, tickSize });
  const gestures = createGestures(chart, surface, sync, () => open.now.peek() !== null);
  const { isMoving, arm, cancel } = gestures;

  manager.on("tool", guarded(report, "changing the tool", (kind) => void (activeTool.value = kind)));
  manager.on("update", guarded(report, "moving", gestures.follow));
  manager.on("gestureEnd", guarded(report, "keeping a change", gestures.keep));
  manager.on("textEdit", guarded(report, "opening a text", ({ id }) => writing.start(id)));
  const stops = [
    sync.onChange(() => void (cancel() || sync.show())),
    watchInterruptions(chart.root, gestures),
    selectByClick(chart, surface),
  ];
  return {
    axis: surface.axis,
    selection: sync.selection,
    isMoving,
    writing: open.now,
    arm,
    cancel,
    select: (ids) => manager.select(ids),
    startWriting: writing.start,
    endWriting: writing.end,
    paintedOf: surface.paintedOf,
    dispose() {
      for (const stop of stops) stop();
      arm(null);
      writing.end(null);
      surface.dispose();
    },
  };
}
