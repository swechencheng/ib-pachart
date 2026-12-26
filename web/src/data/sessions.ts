/** Trade dates: which one a moment belongs to, and which bar of the day it is. */

import type { SessionRow } from "../protocol.ts";
import { BAR_SECONDS, type Session } from "./types.ts";

/** All hours, or only those of the stock market with the quarter of an hour after it. */
export type Hours = "all" | "regular";

export class SessionIndex {
  static readonly empty = new SessionIndex([]);
  readonly all: readonly Session[];

  constructor(rows: readonly SessionRow[]) {
    this.all = rows.map(([date, open, close, rthOpen, rthClose]) => ({ date, open, close, rthOpen, rthClose }));
  }

  /** The session that is open at `time`; null in a break. */
  at(time: number): Session | null {
    const session = this.all[this.#position(time)];
    return session !== undefined && time < session.close ? session : null;
  }

  /** The first session that opens after `time`. */
  after(time: number): Session | null {
    return this.all[this.#position(time) + 1] ?? null;
  }

  /** The position of the last session that opened at or before `time`, -1 when there is none. */
  #position(time: number): number {
    let low = 0;
    let high = this.all.length;
    while (low < high) {
      const middle = (low + high) >> 1;
      if ((this.all[middle]?.open ?? 0) <= time) low = middle + 1;
      else high = middle;
    }
    return low - 1;
  }
}

export function isRegular(session: Session, time: number): boolean {
  return session.rthOpen <= time && time < session.rthClose;
}

/** Where the bars of a session start: longer bars are counted from here. */
export function firstBar(session: Session, hours: Hours): number {
  return hours === "regular" ? session.rthOpen : session.open;
}

/** Bar 1 starts with the regular hours, as price action traders count; null outside of them. */
export function barNumber(session: Session | null, time: number): number | null {
  if (session === null || !isRegular(session, time)) return null;
  return Math.floor((time - session.rthOpen) / BAR_SECONDS) + 1;
}
