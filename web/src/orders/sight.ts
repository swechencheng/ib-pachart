/** What the chart shows where the mouse is: a stronger line, the plus, the fill it points at, the cursor. */

import { type ReadonlySignal, signal } from "@preact/signals";
import type { PlacedMark } from "./fill_painter.ts";
import type { Finder, Spot } from "./finder.ts";

export interface Sight {
  /** The row under the mouse or in the hand. */
  readonly strong: ReadonlySignal<string | null>;
  /** Where the plus belongs, null when there is none. */
  readonly plusY: ReadonlySignal<number | null>;
  /** The fill under the mouse. */
  readonly mark: ReadonlySignal<PlacedMark | null>;
  /** Tells where the mouse is, as long as none of its buttons is pressed. */
  see(spot: Spot | null): void;
  /** Looks again: the chart may have moved below a mouse that rests. */
  refresh(): void;
}

interface SightOptions {
  readonly root: HTMLElement;
  readonly finder: Finder;
  /** The row in the hand. */
  readonly held: ReadonlySignal<string | null>;
  readonly fillAt: (x: number, y: number) => PlacedMark | null;
}

/** For the cursor: something is being pulled, could be pulled, or a press would mean the plus. */
type Pull = "active" | "possible" | "new";

export function createSight({ root, finder, held, fillAt }: SightOptions): Sight {
  const [strong, plusY, mark] = [signal<string | null>(null), signal<number | null>(null), signal<PlacedMark | null>(null)];
  let mouse: Spot | null = null;

  const pullAt = (spot: Spot | null): Pull | null => {
    if (held.peek() !== null) return "active";
    if (spot === null) return null;
    const canPull = (finder.rowAt(spot)?.row.grip ?? null) !== null;
    if (canPull) return "possible";
    return finder.isOnPlus(spot) ? "new" : null;
  };
  const refresh = (): void => {
    const spot = held.peek() === null ? mouse : null;
    const found = spot === null ? null : finder.rowAt(spot);
    strong.value = held.peek() ?? found?.row.key ?? null;
    plusY.value = spot !== null && finder.isForPlus(spot) ? spot.y : null;
    mark.value = spot !== null && spot.isOnPane && found === null ? fillAt(spot.x, spot.y) : null;
    showPull(root, pullAt(spot));
  };
  return {
    strong,
    plusY,
    mark,
    refresh,
    see(spot) {
      mouse = spot;
      refresh();
    },
  };
}

function showPull({ dataset }: HTMLElement, pull: Pull | null): void {
  if (pull === null) delete dataset["pull"];
  else if (dataset["pull"] !== pull) dataset["pull"] = pull;
}
