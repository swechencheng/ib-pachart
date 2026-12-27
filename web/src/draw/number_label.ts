/** Numbers of a drawing on a ground of their own, because candles and lines run below them. */

import type { SceneItem } from "lightweight-charts-drawing";
import { FIGURES, theme } from "../theme.ts";
import { figuresWidth } from "./measure.ts";

const SIZE = 12;
const PADDING = 4;
export const LABEL_HEIGHT = SIZE + 4;

export interface NumberLabel {
  readonly text: string;
  readonly fill: string;
  /** Where the text begins, or where it ends when its anchor is the end. */
  readonly x: number;
  /** The middle of the text. */
  readonly y: number;
  readonly anchor?: "start" | "end";
}

export const labelWidth = (text: string): number => figuresWidth(text, SIZE) + 2 * PADDING;

export function numberLabel({ text, fill, x, y, anchor = "start" }: NumberLabel): SceneItem {
  const w = labelWidth(text);
  const ground: SceneItem = {
    t: "rect",
    x: anchor === "start" ? x - PADDING : x + PADDING - w,
    y: y - LABEL_HEIGHT / 2,
    w,
    h: LABEL_HEIGHT,
    rx: 3,
    fill: theme.ground,
    fillOpacity: 0.7,
  };
  const words: SceneItem = { t: "text", x, y, text, size: SIZE, fill, family: FIGURES, anchor, baseline: "central", pre: true };
  return { t: "group", inert: true, items: [ground, words] };
}
