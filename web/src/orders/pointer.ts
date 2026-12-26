/**
 * What the pointer does with the orders: it finds a line or chip and pulls it, chooses a price with the plus, reads
 * a fill. A mouse may take a line anywhere, a finger only by its chip, so that nobody moves an order while scrolling.
 */

import { effect, type ReadonlySignal, signal } from "@preact/signals";
import type { PriceChart } from "../chart/api.ts";
import { addKeyHandler, KeyOrder } from "../keys.ts";
import { activeTool } from "../state.ts";
import { DRAFT_ROW } from "./draft_rows.ts";
import { choosePrice } from "./drafts.ts";
import type { PlacedMark } from "./fill_painter.ts";
import { createFinder, type Found, type Spot } from "./finder.ts";
import { type Hold, listenToHolds } from "./gesture.ts";
import { pullFrom } from "./pull.ts";
import type { Row } from "./rows.ts";

export interface PointerOptions {
  readonly chart: PriceChart;
  readonly rows: ReadonlySignal<readonly Row[]>;
  readonly fillAt: (x: number, y: number) => PlacedMark | null;
}

export interface Pointer {
  /** The row under the mouse or in the hand. */
  readonly strong: ReadonlySignal<string | null>;
  /** Where the plus belongs, null when there is none. */
  readonly plusY: ReadonlySignal<number | null>;
  /** The fill under the mouse. */
  readonly mark: ReadonlySignal<PlacedMark | null>;
  /** Looks again: the chart may have moved below a mouse that rests. */
  refresh(): void;
  dispose(): void;
}

export function createPointer({ chart, rows, fillAt }: PointerOptions): Pointer {
  const { root } = chart;
  const finder = createFinder(chart, rows);
  const [strong, plusY, mark] = [signal<string | null>(null), signal<number | null>(null), signal<PlacedMark | null>(null)];
  const held = signal<string | null>(null);
  /** Where the mouse is, as long as none of its buttons is pressed. */
  let mouse: Spot | null = null;

  const refresh = (): void => {
    const spot = held.peek() === null ? mouse : null;
    const found = spot === null ? null : finder.rowAt(spot);
    strong.value = held.peek() ?? found?.row.key ?? null;
    plusY.value = spot !== null && finder.isForPlus(spot) ? spot.y : null;
    mark.value = spot !== null && spot.isOnPane && found === null ? fillAt(spot.x, spot.y) : null;
    const canPull = (found?.row.grip ?? null) !== null;
    showPull(root, held.peek() !== null ? "active" : canPull ? "possible" : spot !== null && finder.isOnPlus(spot) ? "new" : null);
  };
  const see = (spot: Spot | null): void => {
    mouse = spot;
    refresh();
  };

  const hold = ({ row: { key, grip }, price }: Found): Hold | null => {
    if (grip === null) return null;
    held.value = key;
    see(null); // until the browser says where it was let go
    return pullFrom(price, grip, chart, () => {
      held.value = null;
      refresh();
    });
  };
  /** The price is chosen with the press already, so that the same movement can correct it. */
  const holdNewPrice = (y: number): Hold | null => {
    const price = chart.ticksAt(y);
    if (price === null) return null;
    choosePrice(price);
    const row = rows.peek().find(({ key }) => key === DRAFT_ROW);
    return row === undefined ? null : hold({ row, price });
  };
  const grab = (event: PointerEvent): Hold | null => {
    if (event.target instanceof Element && event.target.closest("button") !== null) return null;
    const isMouse = event.pointerType === "mouse";
    const spot = finder.spotOf(event);
    const found = isMouse || spot.chip !== null ? finder.rowAt(spot) : null;
    if (found !== null) return hold(found);
    return isMouse && finder.isOnPlus(spot) ? holdNewPrice(spot.y) : null;
  };

  const gesture = listenToHolds({ container: root, grab });
  const stopFollowing = followMouse(root, (event) => see(event === null ? null : finder.spotOf(event)));
  const stopEscape = addKeyHandler(KeyOrder.drag, ({ key }) => key === "Escape" && gesture.cancel());
  // What is filled, cancelled or no longer under control falls out of the hand.
  const stopWatching = effect(() => {
    const isHeld = held.value !== null;
    const canBeHeld = activeTool.value === null && rows.value.some(({ key, grip }) => key === held.value && grip !== null);
    if (isHeld && !canBeHeld) gesture.cancel();
  });
  return {
    strong,
    plusY,
    mark,
    refresh,
    dispose() {
      stopWatching();
      stopEscape();
      gesture.dispose();
      stopFollowing();
      see(null);
    },
  };
}

/** Tells where the mouse is, or null while it has left or something is being pulled with it. */
function followMouse(root: HTMLElement, tell: (event: PointerEvent | null) => void): () => void {
  const listeners = new AbortController();
  const { signal: until } = listeners;
  const look = (event: PointerEvent): void => tell(event.pointerType === "mouse" && event.buttons === 0 ? event : null);
  root.addEventListener("pointermove", look, { capture: true, signal: until });
  root.addEventListener("pointerup", look, { capture: true, signal: until });
  root.addEventListener("pointerleave", () => tell(null), { signal: until });
  return () => listeners.abort();
}

/** For the cursor: whether something is or could be pulled, or a press would mean the plus. */
function showPull({ dataset }: HTMLElement, pull: "possible" | "active" | "new" | null): void {
  if (pull === null) delete dataset["pull"];
  else if (dataset["pull"] !== pull) dataset["pull"] = pull;
}
