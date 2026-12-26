/** Where the bar of the selected drawings stands: near the last press, and clear of what is painted of them. */

import type { Pt, Scene, SceneItem } from "lightweight-charts-drawing";
import type { PaneSize } from "./painter.ts";

export interface BarPlaceOptions {
  readonly bar: PaneSize;
  readonly pane: PaneSize;
  /** Where the trader pressed last. */
  readonly pressX: number;
  /** So much stays free at the right edge. */
  readonly right: number;
}

interface Box {
  readonly left: number;
  readonly top: number;
  readonly right: number;
  readonly bottom: number;
}

/** Between a drawing and the bar there is room for the pointer. */
const GAP = 14;
const BOTTOM = 4;
/** The prices of the bar under the crosshair stand above of this, the drawing tools to the left. */
const TOP = 30;
const LEFT = 52;

/** The top left corner of the bar; null when nothing of the drawings can be seen. */
export function barPlace(scene: Scene, { bar, pane, pressX, right }: BarPlaceOptions): Pt | null {
  const all = extentOf(scene, { left: 0, top: 0, right: pane.width, bottom: pane.height });
  if (all === null) return null;
  const half = bar.width / 2;
  const isWide = all.right - all.left > bar.width;
  const middle = isWide ? within(pressX, all.left + half, all.right - half) : (all.left + all.right) / 2;
  const x = within(middle - half, LEFT, pane.width - bar.width - right);
  const near = extentOf(scene, { left: x, top: 0, right: x + bar.width, bottom: pane.height }) ?? all;
  return { x, y: beside(near, bar.height, pane.height) };
}

function beside({ top, bottom }: Box, height: number, paneHeight: number): number {
  const [above, below] = [top - GAP - height, bottom + GAP];
  if (above >= TOP) return above;
  return below + height <= paneHeight - BOTTOM ? below : TOP;
}

const within = (value: number, low: number, high: number): number => Math.max(low, Math.min(value, high));

/** The smallest box around the parts of a scene that lie in `area`. */
function extentOf(scene: Scene, area: Box): Box | null {
  const boxes = scene.flatMap((item) => boxesOf(item, area));
  if (boxes.length === 0) return null;
  return {
    left: Math.min(...boxes.map(({ left }) => left)),
    top: Math.min(...boxes.map(({ top }) => top)),
    right: Math.max(...boxes.map(({ right }) => right)),
    bottom: Math.max(...boxes.map(({ bottom }) => bottom)),
  };
}

/** Words need no box of their own: they stand on a backdrop or at a line. */
function boxesOf(item: SceneItem, area: Box): readonly Box[] {
  switch (item.t) {
    case "line":
      return cutStroke(item.a, item.b, area);
    case "polygon":
      return item.pts.flatMap((point, index) => cutStroke(point, item.pts[(index + 1) % item.pts.length] ?? point, area));
    case "rect":
      return cutBox({ left: item.x, top: item.y, right: item.x + item.w, bottom: item.y + item.h }, area);
    case "circle":
      return cutBox({ left: item.cx - item.r, top: item.cy - item.r, right: item.cx + item.r, bottom: item.cy + item.r }, area);
    case "group":
      return item.items.flatMap((inner) => boxesOf(inner, area));
    default:
      return [];
  }
}

function cutBox(box: Box, area: Box): readonly Box[] {
  const cut = {
    left: Math.max(box.left, area.left),
    top: Math.max(box.top, area.top),
    right: Math.min(box.right, area.right),
    bottom: Math.min(box.bottom, area.bottom),
  };
  return cut.left <= cut.right && cut.top <= cut.bottom ? [cut] : [];
}

/** The box around the part of a stroke that lies in `area`. */
function cutStroke(a: Pt, b: Pt, area: Box): readonly Box[] {
  const [dx, dy] = [b.x - a.x, b.y - a.y];
  // Where the stroke enters and leaves the area, as parts of its length.
  const [xIn, xOut] = passage(a.x, dx, area.left, area.right);
  const [yIn, yOut] = passage(a.y, dy, area.top, area.bottom);
  const [start, end] = [Math.max(0, xIn, yIn), Math.min(1, xOut, yOut)];
  if (start > end) return [];
  const [xs, ys] = [[a.x + start * dx, a.x + end * dx], [a.y + start * dy, a.y + end * dy]];
  return [{ left: Math.min(...xs), top: Math.min(...ys), right: Math.max(...xs), bottom: Math.max(...ys) }];
}

function passage(from: number, distance: number, low: number, high: number): readonly [number, number] {
  if (distance === 0) return from >= low && from <= high ? [-Infinity, Infinity] : [Infinity, -Infinity];
  const [one, other] = [(low - from) / distance, (high - from) / distance];
  return one < other ? [one, other] : [other, one];
}
