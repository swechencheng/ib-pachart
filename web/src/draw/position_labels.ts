/** What a planned trade says: entry, stop and target, their distance in points and the ratio of the two. */

import type { Scene, SceneItem } from "lightweight-charts-drawing";
import { changeText, priceText } from "../format.ts";
import { FIGURES, theme } from "../theme.ts";
import type { Drawing } from "./drawing.ts";
import type { Grid } from "./labels.ts";

/** Where the box of the position lies in the pane, in pixels. */
export interface PositionPlace {
  readonly left: number;
  readonly right: number;
  readonly yEntry: number;
  readonly yStop: number;
  readonly yTarget: number;
  readonly paneWidth: number;
}

const SIZE = 12;
/** The digits of our fonts are about so wide, in parts of the size. */
const GLYPH = 0.52;
const PADDING = 4;
const HEIGHT = SIZE + 4;
/** Room for a handle between a label and the end of its line. */
const GAP = 9;

/** Target, entry and stop, in this order; nothing for other kinds. */
export function positionLabels({ kind, points, exits }: Drawing, place: PositionPlace, grid: Grid): Scene {
  const entry = points[0]?.ticks;
  if (exits === null || entry === undefined) return [];
  const side = kind === "short-position" ? -1 : 1;
  const { stop, target } = exits;
  const { left, yEntry, yStop, yTarget } = place;
  const beyond = (y: number): number => y + (y < yEntry ? -1 : 1) * (HEIGHT / 2 + 2);
  return [
    label(numbers(entry + side * target, target, grid), theme.target, left + GAP, beyond(yTarget)),
    entryLabel(`${priceText(entry, grid)}  ${ratioText(target / stop)}`, place),
    label(numbers(entry - side * stop, -stop, grid), theme.stop, left + GAP, beyond(yStop)),
  ];
}

const numbers = (price: number, points: number, grid: Grid): string => `${priceText(price, grid)}  ${changeText(points, grid)}`;

/** As the keys of the ticket have it: "2R". */
const ratioText = (ratio: number): string => `${Math.round(ratio * 100) / 100}R`;

function entryLabel(text: string, { right, yEntry, paneWidth }: PositionPlace): SceneItem {
  const width = widthOf(text);
  if (right + GAP + width <= paneWidth) return label(text, theme.ink, right + GAP, yEntry);
  return label(text, theme.ink, Math.min(right, paneWidth) - GAP - width, yEntry - HEIGHT / 2 - 2);
}

const widthOf = (text: string): number => text.length * SIZE * GLYPH + 2 * PADDING;

/** `x` is its left edge, `y` its middle. */
function label(text: string, fill: string, x: number, y: number): SceneItem {
  const backdrop: SceneItem = {
    t: "rect",
    x: x - PADDING,
    y: y - HEIGHT / 2,
    w: widthOf(text),
    h: HEIGHT,
    rx: 3,
    fill: theme.ground,
    fillOpacity: 0.7,
  };
  const words: SceneItem = { t: "text", x, y, text, size: SIZE, fill, family: FIGURES, anchor: "start", baseline: "central", pre: true };
  return { t: "group", inert: true, items: [backdrop, words] };
}
