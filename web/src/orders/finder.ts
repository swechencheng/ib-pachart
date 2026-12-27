/** What lies at a place of the chart: a line or chip to pull, or room for the plus. */

import type { ReadonlySignal } from "@preact/signals";
import type { PriceChart } from "../chart/api.ts";
import { activeTool } from "../state.ts";
import { PLUS_WIDTH } from "./measures.ts";
import { canOrder } from "./offers.ts";
import type { Row, Stroke } from "./rows.ts";

/** Where the pointer is, in CSS pixels from the upper left corner of the pane. */
export interface Spot {
  readonly x: number;
  readonly y: number;
  /** The row whose chip is here. */
  readonly chip: string | null;
  /** On the chart itself: neither on an axis nor on something that lies on the chart. */
  readonly isOnPane: boolean;
}

/** A row and the price from which it is pulled: that of the line that was found. */
export interface Found {
  readonly row: Row;
  readonly price: number;
}

export interface Finder {
  spotOf(event: PointerEvent): Spot;
  /** The line or chip that is here. */
  rowAt(spot: Spot): Found | null;
  /** Whether the plus shows itself at this height. */
  isForPlus(spot: Spot): boolean;
  /** Whether a press here would mean the plus. */
  isOnPlus(spot: Spot): boolean;
}

/** So far from a line does the mouse still take it, in CSS pixels. */
const REACH = 5;

export function createFinder(chart: PriceChart, rows: ReadonlySignal<readonly Row[]>): Finder {
  const rowAt = ({ chip, isOnPane, y }: Spot): Found | null => {
    if (activeTool.peek() !== null) return null;
    if (chip === null) return isOnPane ? lineAt(rows.peek(), y, chart.yOf) : null;
    const row = rows.peek().find(({ key }) => key === chip);
    return row === undefined ? null : { row, price: row.price };
  };
  const isForPlus = (spot: Spot): boolean =>
    spot.isOnPane && activeTool.peek() === null && canOrder.peek() && rowAt(spot) === null;
  return {
    spotOf: (event) => spotOf(event, chart),
    rowAt,
    isForPlus,
    isOnPlus: (spot) => spot.x >= chart.chart.paneSize().width - PLUS_WIDTH && isForPlus(spot),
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

/** The nearest line that can be pulled. */
function lineAt(rows: readonly Row[], y: number, yOf: PriceChart["yOf"]): Found | null {
  const near = rows.flatMap((row) =>
    row.strokes.flatMap((stroke) => {
      const distance = Math.abs((yOf(stroke.price) ?? Infinity) - y);
      return row.grip === null || distance > REACH ? [] : [{ row, price: stroke.price, distance, rank: rankOf(row, stroke) }];
    }),
  );
  return near.toSorted((a, b) => b.distance - a.distance || a.rank - b.rank).at(-1) ?? null;
}

/**
 * Of lines at one price: a draft goes first, with it nothing can go wrong, then an order that works, then one that
 * waits. Of two that work it is the newer one: when that reverses the position the server moves the stop along.
 */
function rankOf({ kind }: Row, { dash }: Stroke): number {
  if (kind === "draft") return 2;
  return dash === "solid" ? 1 : 0;
}
