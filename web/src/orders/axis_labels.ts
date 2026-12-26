/** The prices of the lines on the axis. The library moves them apart where they would lie on each other. */

import type { ISeriesPrimitiveAxisView } from "lightweight-charts";
import { theme } from "../theme.ts";

export interface Label {
  readonly text: string;
  readonly y: number;
  readonly colour: string;
  /** An order at the broker, not only a wish. */
  readonly isFull: boolean;
}

export interface AxisLabels {
  set(labels: readonly Label[]): void;
  /** The same list as long as there are not more labels than before: the library builds its own ones for a new list. */
  views(): readonly ISeriesPrimitiveAxisView[];
}

export function createAxisLabels(): AxisLabels {
  let labels: readonly Label[] = [];
  let views: readonly ISeriesPrimitiveAxisView[] = [];
  return {
    set(next) {
      labels = next;
      if (next.length > views.length) views = next.map((_, index) => viewOf(() => labels[index]));
    },
    views: () => views,
  };
}

function viewOf(label: () => Label | undefined): ISeriesPrimitiveAxisView {
  return {
    coordinate: () => label()?.y ?? 0,
    // The axis makes room for every text, also for one that is not visible.
    text: () => label()?.text ?? "",
    textColor: () => (label()?.isFull === false ? (label()?.colour ?? theme.ink) : theme.ground),
    backColor: () => (label()?.isFull === false ? theme.key : (label()?.colour ?? theme.key)),
    visible: () => label() !== undefined,
    tickVisible: () => false,
  };
}
