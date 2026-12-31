/**
 * What the pointer does with the orders: it finds a line or chip and pulls it, chooses a price with the plus, reads
 * a fill. A mouse may take a line anywhere, a finger only by its chip, so that nobody moves an order while scrolling.
 */

import { computed, effect, type ReadonlySignal, signal } from "@preact/signals";
import type { PriceChart } from "../chart/api.ts";
import { addKeyHandler, KeyOrder } from "../keys.ts";
import { trade } from "../state.ts";
import { DRAFT_ROW } from "./draft_rows.ts";
import { choosePrice, dropDrafts } from "./drafts.ts";
import type { PlacedMark } from "./fill_painter.ts";
import { createFinder, type Found } from "./finder.ts";
import { type Gesture, type Hold, listenToHolds } from "./gesture.ts";
import { pullFrom } from "./pull.ts";
import { isInReach } from "./readiness.ts";
import type { Row } from "./rows.ts";
import { createSight, type Sight } from "./sight.ts";

type Rows = ReadonlySignal<readonly Row[]>;

export interface PointerOptions {
  readonly chart: PriceChart;
  readonly rows: Rows;
  readonly fillAt: (x: number, y: number) => PlacedMark | null;
  /** Whether another chip than this one was at this height a moment ago. */
  readonly hadOther: (chip: string, y: number) => boolean;
}

export interface Pointer extends Pick<Sight, "strong" | "plusY" | "mark" | "refresh"> {
  dispose(): void;
}

/** Nobody gets the press, and it does nothing. */
const IGNORED: Hold = { move: () => undefined, drop: () => undefined, cancel: () => undefined };

export function createPointer({ chart, rows, fillAt, hadOther }: PointerOptions): Pointer {
  const { root } = chart;
  const held = signal<string | null>(null);
  const finder = createFinder(chart, rows);
  const { strong, plusY, mark, see, refresh } = createSight({ root, finder, held, fillAt });

  const hold = ({ row: { key, grip }, price }: Found): Hold | null => {
    if (grip === null) return null;
    held.value = key;
    see(null); // until the browser says where it was let go
    return pullFrom(price, grip, chart, () => {
      held.value = null;
      refresh();
    });
  };
  const grab = (event: PointerEvent): Hold | null => {
    const spot = finder.spotOf(event);
    if (spot.chip !== null && hadOther(spot.chip, spot.y)) return IGNORED;
    if (event.target instanceof Element && event.target.closest("button") !== null) return null;
    const isMouse = event.pointerType === "mouse";
    const found = isMouse || spot.chip !== null ? finder.rowAt(spot) : null;
    const isPlus = isMouse && found === null && finder.isOnPlus(spot);
    const grabbed = isPlus ? newPrice(spot.y, chart, rows) : found;
    return grabbed === null ? null : hold(grabbed);
  };

  const gesture = listenToHolds({ container: root, grab });
  const endings = [
    followMouse(root, (event) => see(event === null ? null : finder.spotOf(event))),
    addKeyHandler(KeyOrder.drag, ({ key }) => key === "Escape" && gesture.cancel()),
    addKeyHandler(KeyOrder.page, ({ key }) => key === "Escape" && dropDrafts()),
    letGoOfLost(gesture, held, rows),
  ];
  return {
    strong,
    plusY,
    mark,
    refresh,
    dispose() {
      for (const end of endings) end();
      gesture.dispose();
      see(null);
    },
  };
}

/** The price is chosen with the press already, so that the same movement can correct it. */
function newPrice(y: number, chart: PriceChart, rows: Rows): Found | null {
  const price = chart.ticksAt(y);
  if (price === null) return null;
  choosePrice(price);
  const row = rows.peek().find(({ key }) => key === DRAFT_ROW);
  return row === undefined ? null : { row, price };
}

/**
 * What is filled, cancelled or no longer under control falls out of the hand. So does everything when the account changes:
 * each account counts its orders by itself, and the same number can be an order in the other one too.
 */
function letGoOfLost(gesture: Gesture, held: ReadonlySignal<string | null>, rows: Rows): () => void {
  const account = computed(() => trade.value?.account);
  let known = account.peek();
  return effect(() => {
    const isSameAccount = account.value === known;
    known = account.value;
    const isHeld = held.value !== null;
    const isThere = isInReach.value && rows.value.some(({ key, grip }) => key === held.value && grip !== null);
    if (isHeld && !(isThere && isSameAccount)) gesture.cancel();
  });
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
