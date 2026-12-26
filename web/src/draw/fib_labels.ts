/** The prices of the fib levels, as far as there is room for them, in the font of the numbers. */

import type { Scene, SceneItem } from "lightweight-charts-drawing";
import { FIGURES } from "../theme.ts";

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
    return shown.includes(item) ? [inFigures(item)] : [];
  });
}

const inFigures = (label: Label): Label => ({
  ...label,
  items: label.items.map((item) => (item.t === "text" ? { ...item, family: FIGURES } : item)),
});

const isLabel = (item: SceneItem): item is Label => item.t === "group" && item.items[0]?.t === "text";

function heightOf({ items: [text] }: Label): number {
  return text?.t === "text" ? text.y : 0;
}
