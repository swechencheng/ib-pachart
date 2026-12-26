/**
 * What the pointer finds among the orders: a line or chip to pull, the plus, a fill. A mouse may take a line
 * anywhere, a finger only by its chip, so that nobody moves an order while scrolling.
 */

import { effect, type ReadonlySignal, signal } from "@preact/signals";
import type { PriceChart } from "../chart/api.ts";
import { addKeyHandler, KeyOrder } from "../keys.ts";
import { activeTool } from "../state.ts";
import { DRAFT_ROW } from "./draft_rows.ts";
import { choosePrice } from "./drafts.ts";
import type { PlacedMark } from "./fill_painter.ts";
import { type Hold, listenToHolds } from "./gesture.ts";
import { PLUS_WIDTH } from "./measures.ts";
import { canOrder } from "./offers.ts";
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

/** A row and the price from which it is pulled: that of the line that was grabbed. */
interface Grabbed {
  readonly row: Row;
  readonly price: number;
}

interface Spot {
  readonly x: number;
  readonly y: number;
  /** The row whose chip is here. */
  readonly chip: string | null;
  /** On the chart itself: neither on an axis nor on something that lies on the chart. */
  readonly isOnPane: boolean;
}

/** So far from a line does the mouse still take it, in CSS pixels. */
const REACH = 5;

export function createPointer({ chart, rows, fillAt }: PointerOptions): Pointer {
  const { root } = chart;
  const [strong, plusY, mark] = [signal<string | null>(null), signal<number | null>(null), signal<PlacedMark | null>(null)];
  const held = signal<string | null>(null);
  /** Where the mouse is, as long as none of its buttons is pressed. */
  let mouse: Spot | null = null;

  const rowOf = (key: string): Row | null => rows.peek().find((row) => row.key === key) ?? null;

  const foundAt = ({ chip, isOnPane, y }: Spot): Grabbed | null => {
    if (activeTool.peek() !== null) return null;
    if (chip === null) return isOnPane ? lineAt(rows.peek(), y, chart.yOf) : null;
    const row = rowOf(chip);
    return row === null ? null : { row, price: row.price };
  };
  const isForPlus = (spot: Spot): boolean =>
    spot.isOnPane && activeTool.peek() === null && canOrder.peek() && foundAt(spot) === null;
  const isOnPlus = (spot: Spot): boolean => isForPlus(spot) && spot.x >= chart.chart.paneSize().width - PLUS_WIDTH;

  const refresh = (): void => {
    const spot = held.peek() === null ? mouse : null;
    const found = spot === null ? null : foundAt(spot);
    strong.value = held.peek() ?? found?.row.key ?? null;
    plusY.value = spot !== null && isForPlus(spot) ? spot.y : null;
    mark.value = spot !== null && spot.isOnPane && found === null ? fillAt(spot.x, spot.y) : null;
    const canPull = (found?.row.grip ?? null) !== null;
    showPull(root, held.peek() !== null ? "active" : canPull ? "possible" : spot !== null && isOnPlus(spot) ? "new" : null);
  };

  const hold = ({ row: { key, grip }, price: start }: Grabbed): Hold | null => {
    if (grip === null) return null;
    const releaseScale = chart.holdScale();
    chart.chart.clearCrosshairPosition(); // its label would hide the new price on the axis
    held.value = key;
    mouse = null; // until the browser says where it was let go
    refresh();
    let last = start;
    const end = (finish: () => void) => (): void => {
      held.value = null;
      releaseScale();
      finish();
      refresh();
    };
    return {
      move(dy) {
        const price = priceAt(chart, start, dy);
        if (price === null || price === last) return;
        last = price;
        grip.move(price);
      },
      drop: end(grip.drop),
      cancel: end(grip.cancel),
    };
  };

  /** The price is chosen with the press already, so that the same movement can correct it. */
  const holdNewPrice = (y: number): Hold | null => {
    const price = chart.ticksAt(y);
    if (price === null) return null;
    choosePrice(price);
    const row = rowOf(DRAFT_ROW);
    return row === null ? null : hold({ row, price });
  };

  const grab = (event: PointerEvent): Hold | null => {
    if (event.target instanceof Element && event.target.closest("button") !== null) return null;
    const isMouse = event.pointerType === "mouse";
    const spot = spotOf(event, chart);
    const found = isMouse || spot.chip !== null ? foundAt(spot) : null;
    if (found !== null) return hold(found);
    return isMouse && isOnPlus(spot) ? holdNewPrice(spot.y) : null;
  };

  const gesture = listenToHolds({ container: root, grab });
  const hover = (event: PointerEvent): void => {
    // With a button pressed the chart or a drawing is being pulled.
    mouse = event.pointerType === "mouse" && event.buttons === 0 ? spotOf(event, chart) : null;
    refresh();
  };
  const leave = (): void => {
    mouse = null;
    refresh();
  };
  const listeners = new AbortController();
  const untilTheEnd = { signal: listeners.signal };
  root.addEventListener("pointermove", hover, { ...untilTheEnd, capture: true });
  root.addEventListener("pointerup", hover, { ...untilTheEnd, capture: true });
  root.addEventListener("pointerleave", leave, untilTheEnd);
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
      listeners.abort();
      leave();
    },
  };
}

function spotOf({ target, clientX, clientY }: PointerEvent, { chart, root }: PriceChart): Spot {
  const { left, top } = root.getBoundingClientRect();
  const [x, y] = [clientX - left, clientY - top];
  const { width, height } = chart.paneSize();
  // After a drag the browser reports the element that has kept the pointer, not the one below it.
  const below = target === root ? document.elementFromPoint(clientX, clientY) : target;
  const element = below instanceof Element ? below : null;
  const isOnPane = chart.chartElement().contains(element) && x >= 0 && x < width && y >= 0 && y < height;
  return { x, y, chip: element?.closest<HTMLElement>(".order-chip")?.dataset["row"] ?? null, isOnPane };
}

/** The nearest line that can be pulled; of lines at one price the one that is drawn last. */
function lineAt(rows: readonly Row[], y: number, yOf: PriceChart["yOf"]): Grabbed | null {
  let best: Grabbed | null = null;
  let reach = REACH;
  for (const row of rows) {
    if (row.grip === null) continue;
    for (const { price } of row.strokes) {
      const distance = Math.abs((yOf(price) ?? Infinity) - y);
      if (distance > reach) continue;
      [best, reach] = [{ row, price }, distance];
    }
  }
  return best;
}

/** The tick at this distance from the start. A line never leaves the pane, unless it has come from outside. */
function priceAt({ chart, yOf, ticksAt }: PriceChart, start: number, dy: number): number | null {
  const from = yOf(start);
  if (from === null) return null;
  const [top, bottom] = [Math.min(0, from), Math.max(chart.paneSize().height, from)];
  const price = ticksAt(Math.min(Math.max(from + dy, top), bottom));
  const y = price === null ? null : yOf(price);
  if (price === null || y === null) return null;
  return y < top ? price - 1 : y > bottom ? price + 1 : price;
}

/** For the cursor: whether something is or could be pulled, or a press would mean the plus. */
function showPull({ dataset }: HTMLElement, pull: "possible" | "active" | "new" | null): void {
  if (pull === null) delete dataset["pull"];
  else if (dataset["pull"] !== pull) dataset["pull"] = pull;
}
