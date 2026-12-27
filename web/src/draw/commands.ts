/** What the trader can do with the drawings besides moving them: from the keys, the tool bar and the bar at a drawing. */

import type { PriceChart } from "../chart/api.ts";
import { activeTool, notify } from "../state.ts";
import type { Book } from "./book.ts";
import { type Drawing, type Look, withLook } from "./drawing.ts";
import type { DrawingLayer } from "./layer.ts";
import { rememberLook } from "./looks.ts";
import type { TimeAxis } from "./time_axis.ts";
import { isMac, type ToolKind } from "./tools.ts";

export interface Commands {
  /** Take a tool, or put it away when it is the active one. */
  toggleTool(kind: ToolKind): void;
  undo(): void;
  redo(): void;
  /** False when nothing is selected. */
  removeSelected(): boolean;
  removeAll(): void;
  duplicateSelected(): void;
  setLook(change: Partial<Look>): void;
  toggleLock(): void;
  /** Drops what is going on, else puts the tool away, else clears the selection. False when there was nothing. */
  escape(): boolean;
}

/** How far a copy lies from its original, in pixels. */
const COPY_OFFSET = 16;
const LOCKED = "Locked drawings stay. Unlock them to delete them.";

export function createCommands(chart: PriceChart, layer: DrawingLayer, book: Book): Commands {
  const isSelected = ({ id }: Drawing): boolean => layer.selection.peek().includes(id);
  const selected = (): readonly Drawing[] => book.drawings.peek().filter(isSelected);
  const changeSelected = (change: (drawing: Drawing) => Drawing): void =>
    book.record(book.drawings.peek().map((drawing) => (isSelected(drawing) ? change(drawing) : drawing)));

  return {
    toggleTool: (kind) => layer.arm(activeTool.peek() === kind ? null : kind),
    undo: () => void (layer.cancel() || book.undo()),
    redo: () => void (layer.cancel() || book.redo()),
    removeSelected() {
      layer.cancel();
      const doomed = selected();
      if (doomed.length === 0) return false;
      if (doomed.every(({ isLocked }) => isLocked)) notify("info", LOCKED);
      book.record(book.drawings.peek().filter((drawing) => drawing.isLocked || !isSelected(drawing)));
      return true;
    },
    removeAll() {
      layer.cancel();
      const all = book.drawings.peek();
      const kept = all.filter(({ isLocked }) => isLocked);
      const count = all.length - kept.length;
      if (count === 0 && kept.length > 0) notify("info", LOCKED);
      if (count === 0) return;
      book.record(kept);
      notify("info", `Deleted ${count === 1 ? "1 drawing" : `${count} drawings`}. ${undoKey()} brings back what you deleted.`);
    },
    duplicateSelected() {
      const copies = selected().map((drawing) => copyOf(drawing, chart, layer.axis));
      book.record([...book.drawings.peek(), ...copies]);
      layer.select(copies.map(({ id }) => id));
    },
    setLook(change) {
      changeSelected((drawing) => withLook(drawing, change));
      for (const { kind, look } of selected()) rememberLook(kind, look);
    },
    toggleLock() {
      const isLocked = !selected().every((drawing) => drawing.isLocked);
      changeSelected((drawing) => ({ ...drawing, isLocked }));
    },
    escape() {
      const wasBusy = layer.cancel();
      if (activeTool.peek() !== null) layer.arm(null);
      else if (wasBusy) return true;
      else if (layer.selection.peek().length === 0) return false;
      else layer.select([]);
      return true;
    },
  };
}

const undoKey = (): string => (isMac() ? "⌘Z" : "Ctrl+Z");

/** All points move by the same number of bars and ticks, so the copy has the shape of the original. */
function copyOf(drawing: Drawing, chart: PriceChart, axis: TimeAxis): Drawing {
  const first = drawing.points[0];
  const bars = first === undefined ? 0 : barsWithin(first.time, axis);
  const ticks = first === undefined ? 0 : ticksWithin(first.ticks, chart);
  const later = (time: number): number => {
    const index = axis.indexOf(time);
    return (index === null ? null : axis.timeOf(index + bars)) ?? time;
  };
  return {
    ...drawing,
    id: newId(),
    isLocked: false,
    points: drawing.points.map((point) => ({ time: later(point.time), ticks: point.ticks - ticks })),
  };
}

function barsWithin(time: number, axis: TimeAxis): number {
  const index = axis.indexOf(time);
  const next = index === null ? null : axis.timeOf(index + 1);
  const [here, there] = [axis.xOf(time), next === null ? null : axis.xOf(next)];
  return here === null || there === null || there <= here ? 1 : Math.max(1, Math.round(COPY_OFFSET / (there - here)));
}

function ticksWithin(ticks: number, chart: PriceChart): number {
  const [here, below] = [chart.yOf(ticks), chart.yOf(ticks - 1)];
  return here === null || below === null || below <= here ? 1 : Math.max(1, Math.round(COPY_OFFSET / (below - here)));
}

/** Also on a page that came over plain http, where `crypto.randomUUID` is missing. */
const newId = (): string => Array.from(crypto.getRandomValues(new Uint32Array(2)), (part) => part.toString(36)).join("");
