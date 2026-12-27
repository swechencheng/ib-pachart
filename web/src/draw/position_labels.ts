/** What a planned trade says: entry, stop and target, their distance in points and the ratio of the two. */

import type { Scene, SceneItem } from "lightweight-charts-drawing";
import { changeText, priceText } from "../format.ts";
import { theme } from "../theme.ts";
import type { Drawing } from "./drawing.ts";
import type { Grid } from "./labels.ts";
import { LABEL_HEIGHT, labelWidth, numberLabel } from "./number_label.ts";

/** Where the box of the position lies in the pane, in pixels. */
export interface PositionPlace {
  readonly left: number;
  readonly right: number;
  readonly yEntry: number;
  readonly yStop: number;
  readonly yTarget: number;
  readonly paneWidth: number;
}

/** Room for a handle between a label and the end of its line. */
const GAP = 9;

/** Target, entry and stop, in this order; nothing for other kinds. */
export function positionLabels({ kind, points, exits }: Drawing, place: PositionPlace, grid: Grid): Scene {
  const entry = points[0]?.ticks;
  if (exits === null || entry === undefined) return [];
  const side = kind === "short-position" ? -1 : 1;
  const { stop, target } = exits;
  const { left, yEntry, yStop, yTarget } = place;
  const beyond = (y: number): number => y + (y < yEntry ? -1 : 1) * (LABEL_HEIGHT / 2 + 2);
  const x = left + GAP;
  return [
    numberLabel({ text: numbers(entry + side * target, target, grid), fill: theme.target, x, y: beyond(yTarget) }),
    entryLabel(`${priceText(entry, grid)}  ${ratioText(target / stop)}`, place),
    numberLabel({ text: numbers(entry - side * stop, -stop, grid), fill: theme.stop, x, y: beyond(yStop) }),
  ];
}

const numbers = (price: number, points: number, grid: Grid): string => `${priceText(price, grid)}  ${changeText(points, grid)}`;

/** As the keys of the ticket have it: "2R". */
const ratioText = (ratio: number): string => `${Math.round(ratio * 100) / 100}R`;

function entryLabel(text: string, { right, yEntry, paneWidth }: PositionPlace): SceneItem {
  const width = labelWidth(text);
  if (right + GAP + width <= paneWidth) return numberLabel({ text, fill: theme.ink, x: right + GAP, y: yEntry });
  const x = Math.min(right, paneWidth) - GAP - width;
  return numberLabel({ text, fill: theme.ink, x, y: yEntry - LABEL_HEIGHT / 2 - 2 });
}
