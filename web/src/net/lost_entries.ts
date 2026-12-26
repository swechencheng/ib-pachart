/** Armed entries live in the memory of the server: after a restart they are gone, and nobody would say so. */

import { BAR_SECONDS } from "../data/types.ts";
import type { Armed, Trade } from "../protocol.ts";

/** The end of a bar is seen by the clock of the exchange, orders and trades are stamped by the one of the server. */
const TOLERANCE_SECONDS = 2;

/** How many armed entries of the page have vanished: `before` is what it knew, `now` what a new connection tells. */
export function lostEntries(before: Trade | null, now: Trade): number {
  if (before === null || now.armed.length > 0 || now.other?.account === before.account) return 0;
  return before.armed.filter((entry) => !hasBecomeAnOrder(entry, now)).length;
}

function hasBecomeAnOrder({ symbol, side, bar }: Armed, now: Trade): boolean {
  const since = bar + BAR_SECONDS - TOLERANCE_SECONDS;
  return (
    now.groups.some((group) => group.symbol === symbol && group.side === side && group.created >= since) ||
    now.fills.some((fill) => fill.symbol === symbol && fill.side === side && fill.role === "entry" && fill.time >= since)
  );
}
