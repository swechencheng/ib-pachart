/** The prices of the fib levels, as far as there is room for them. */

import type { Scene, SceneItem } from "lightweight-charts-drawing";
import { theme } from "../theme.ts";
import { numberLabel } from "./number_label.ts";

/** Nearer to each other two lines of numbers cannot be read, in pixels. */
const LINE_HEIGHT = 13;
/** The start of the move and twice the move come first, then its end, then the halves. */
const IMPORTANCE = [0, 4, 2, 1, 3] as const;

type Label = Extract<SceneItem, { t: "group" }>;

/** The scene of a fib drawing without the prices that would run into a more important one. */
export function withClearLabels(scene: Scene): Scene {
  const labels = scene.filter(isLabel);
  let shown: readonly Label[] = [];
  for (const index of IMPORTANCE) {
    const label = labels[index];
    const isClear = label !== undefined && shown.every((other) => Math.abs(heightOf(other) - heightOf(label)) >= LINE_HEIGHT);
    if (isClear) shown = [...shown, label];
  }
  return scene.flatMap((item): Scene => {
    if (!isLabel(item)) return [item];
    return shown.includes(item) ? item.items.map(onGround) : [];
  });
}

/** The library lets them end shortly before their line. */
const onGround = (item: SceneItem): SceneItem =>
  item.t === "text" ? numberLabel({ text: item.text, fill: item.fill ?? theme.ink, x: item.x, y: item.y, anchor: "end" }) : item;

const isLabel = (item: SceneItem): item is Label => item.t === "group" && item.items[0]?.t === "text";

function heightOf({ items: [text] }: Label): number {
  return text?.t === "text" ? text.y : 0;
}
