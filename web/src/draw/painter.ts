/** What is painted of the drawings: the shapes of the library in the look of the page, and our own numbers on trades. */

import { type Coords, type Drawing as LibraryDrawing, type Pt, type Scene, type SceneItem, sceneOf } from "lightweight-charts-drawing";
import { theme } from "../theme.ts";
import { dress } from "./dress.ts";
import { withClearLabels } from "./fib_labels.ts";
import type { Grid } from "./labels.ts";
import { fromLibrary } from "./library.ts";
import { positionLabels } from "./position_labels.ts";
import type { Report } from "./report.ts";

export interface PaintState {
  readonly drawings: readonly LibraryDrawing[];
  readonly selection: readonly string[];
  /** What is under the pointer; `anchor` is the number of the handle or -1. */
  readonly hovered: { readonly id: string; readonly anchor: number } | null;
  /** A tool is armed: the drawings do not react to the pointer. */
  readonly isArmed: boolean;
}

export interface PaneSize {
  readonly width: number;
  readonly height: number;
}

export interface PaintTools {
  readonly coords: Coords;
  readonly grid: Grid;
  readonly report: Report;
}

const DOT_RADIUS = 3;

/** One drawing that fails is left out and reported; the others are painted. */
export function paintDrawings(state: PaintState, size: PaneSize, tools: PaintTools): Scene {
  return state.drawings.flatMap((drawing) => {
    try {
      return paintOne(drawing, state, size, tools);
    } catch (error) {
      tools.report(`painting a ${drawing.kind}`, error);
      return [];
    }
  });
}

function paintOne(drawing: LibraryDrawing, state: PaintState, size: PaneSize, { coords, grid }: PaintTools): Scene {
  const points = project(drawing, coords);
  if (points === null || isBeingWritten(drawing)) return [];
  const isSelected = state.selection.includes(drawing.id);
  const hovered = state.hovered?.id === drawing.id && drawing.locked !== true && !state.isArmed ? state.hovered : null;
  const scene = sceneOf(drawing, points, {
    w: size.width,
    h: size.height,
    coords,
    selected: (isSelected && drawing.locked !== true) || hovered !== null,
    hovered: hovered !== null,
    textSelected: isSelected,
  });
  return [
    ...dress(drawing.kind === "fib-retracement" ? withClearLabels(scene) : scene, { isSelected, hoveredHandle: hovered?.anchor ?? -1, pixelRatio: devicePixelRatio }),
    ...tradeLabels(drawing, points, size, { coords, grid }),
    ...(isSelected && drawing.locked === true ? points.map(dot) : []),
  ];
}

/** Its words stand in a field above the chart meanwhile, see writing.ts. */
const isBeingWritten = ({ kind, text = "" }: LibraryDrawing): boolean => kind === "text" && text === "";

/** Null when a point has no place on the chart. */
export function project(drawing: LibraryDrawing, coords: Coords): Pt[] | null {
  const points: Pt[] = [];
  for (const { time, price } of drawing.points) {
    const [x, y] = [coords.timeToX(time), coords.priceToY(price)];
    if (x === null || y === null) return null;
    points.push({ x, y });
  }
  return points;
}

const dot = ({ x, y }: Pt): SceneItem => ({ t: "circle", cx: x, cy: y, r: DOT_RADIUS, fill: theme.inkSoft });

function tradeLabels(
  drawing: LibraryDrawing,
  [entry, end]: readonly Pt[],
  { width }: PaneSize,
  { coords, grid }: Pick<PaintTools, "coords" | "grid">,
): Scene {
  const { stopLevel, profitLevel } = drawing.style;
  const price = drawing.points[0]?.price;
  if (stopLevel === undefined || profitLevel === undefined || price === undefined) return [];
  const side = drawing.kind === "short-position" ? -1 : 1;
  const [yStop, yTarget] = [coords.priceToY(price - side * stopLevel), coords.priceToY(price + side * profitLevel)];
  if (entry === undefined || end === undefined || yStop === null || yTarget === null) return [];
  return positionLabels(
    fromLibrary(drawing, grid.tickSize),
    { left: Math.min(entry.x, end.x), right: Math.max(entry.x, end.x), yEntry: entry.y, yStop, yTarget, paneWidth: width },
    grid,
  );
}
