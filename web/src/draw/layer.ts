/** The drawings of one book on a chart: what the trader can do with them there, and what the page can. */

import { type ReadonlySignal, signal } from "@preact/signals";
import type { PriceChart } from "../chart/api.ts";
import type { Hours } from "../data/sessions.ts";
import { activeTool } from "../state.ts";
import type { Book } from "./book.ts";
import type { Drawing } from "./drawing.ts";
import { watchInterruptions } from "./interruptions.ts";
import type { Grid } from "./labels.ts";
import { fromLibrary } from "./library.ts";
import { createSurface } from "./manager.ts";
import { guarded, type Report } from "./report.ts";
import { createSync } from "./sync.ts";
import type { TimeAxis } from "./time_axis.ts";
import type { ToolKind } from "./tools.ts";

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
  /** The words that were written; null leaves the old ones. A text without words is removed. */
  endWriting(words: string | null): void;
  /** Drops what the pointer is doing and the points of an unfinished drawing. False when there was nothing. */
  cancel(): boolean;
  /** The book lives on. */
  dispose(): void;
}

export function createLayer(chart: PriceChart, book: Book, { hours, grid, report }: LayerOptions): DrawingLayer {
  const surface = createSurface(chart, { hours, grid: () => grid, report });
  const { manager } = surface;
  const isMoving = signal(false);
  const writing = signal<Drawing | null>(null);
  const sync = createSync(surface, book, grid.tickSize, (drawings) => withoutOpenWords(drawings, writing.peek()));

  const commit = (): void => {
    isMoving.value = false;
    if (writing.peek() === null) sync.record();
  };
  const cancel = (): boolean => {
    if (surface.heldBy() === null && !surface.isPlacing()) return false;
    surface.release();
    manager.cancelPending();
    isMoving.value = false;
    sync.show();
    return true;
  };
  const startWriting = (id: string): void => {
    const text = manager.get(id);
    if (text === undefined || text.locked === true) return;
    writing.value = fromLibrary(text, grid.tickSize);
    sync.show();
  };
  const endWriting = (words: string | null): void => {
    const text = writing.peek();
    if (text === null) return;
    writing.value = null;
    sync.write(withWords(book.drawings.peek(), text, words ?? text.text));
  };
  const arm = (kind: ToolKind | null): void => {
    cancel();
    if (kind !== null) manager.select([]);
    if (kind !== manager.tool()) manager.setTool(kind);
  };

  manager.on("tool", guarded(report, "changing the tool", (kind) => void (activeTool.value = kind)));
  manager.on("update", guarded(report, "moving", () => void (isMoving.value = surface.heldBy() !== null)));
  manager.on("textEdit", guarded(report, "opening a text", ({ id }) => startWriting(id)));
  manager.on("gestureEnd", guarded(report, "keeping a change", commit));
  const stopShowing = sync.onChange(() => void (cancel() || sync.show()));
  const stopWatching = watchInterruptions(chart.root, {
    heldBy: surface.heldBy,
    cancel,
    finish() {
      surface.release();
      commit();
    },
    putToolAway() {
      const wasActive = manager.tool() !== null;
      arm(null);
      return wasActive;
    },
  });
  return {
    axis: surface.axis,
    selection: sync.selection,
    isMoving,
    writing,
    arm,
    select: (ids) => manager.select(ids),
    endWriting,
    cancel,
    dispose() {
      stopShowing();
      stopWatching();
      arm(null);
      endWriting(null);
      surface.dispose();
    },
  };
}

/** While a text is written its words stand in a field above the chart, not on the canvas. */
const withoutOpenWords = (drawings: readonly Drawing[], open: Drawing | null): readonly Drawing[] =>
  open === null ? drawings : withDrawing(drawings, { ...open, text: "" });

const withWords = (drawings: readonly Drawing[], text: Drawing, words: string): readonly Drawing[] =>
  words.trim() === "" ? drawings.filter(({ id }) => id !== text.id) : withDrawing(drawings, { ...text, text: words });

function withDrawing(drawings: readonly Drawing[], changed: Drawing): readonly Drawing[] {
  const isKnown = drawings.some(({ id }) => id === changed.id);
  return isKnown ? drawings.map((item) => (item.id === changed.id ? changed : item)) : [...drawings, changed];
}
