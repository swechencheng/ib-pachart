/**
 * How large a new position is. The library takes a fifth of the visible prices to each side of the entry. Near an
 * edge of the pane that is too much: a stop that cannot be seen cannot be moved.
 */

import type { PriceChart } from "../chart/api.ts";
import type { Drawing } from "./drawing.ts";

/** Room for the numbers above and below the box, at the top also for the prices of the bar, in pixels. */
const TOP = 48;
const BOTTOM = 24;
/** A smaller box has its handles on top of each other. */
const LEAST = 24;

export function inSight(drawing: Drawing, { chart, yOf, ticksAt }: PriceChart): Drawing {
  const { exits, points } = drawing;
  const entry = points[0]?.ticks;
  const y = entry === undefined ? null : yOf(entry);
  if (exits === null || entry === undefined || y === null) return drawing;
  const room = Math.max(LEAST, Math.min(y - TOP, chart.paneSize().height - BOTTOM - y));
  const size = Math.min(exits.stop, Math.max(1, entry - (ticksAt(y + room) ?? entry)));
  return { ...drawing, exits: { stop: size, target: size } };
}
