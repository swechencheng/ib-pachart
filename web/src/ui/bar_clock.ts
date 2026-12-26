/** What the countdown shows at a given second: the time until the running bar closes, or until the market opens. */

import { barNumber, type SessionIndex } from "../data/sessions.ts";
import { BAR_SECONDS } from "../data/types.ts";
import type { MarketStatus } from "../protocol.ts";

/** The trader has to act before the bar closes: these are the last seconds to look, and the last ones to decide. */
const SOON_SECONDS = 30;
const LAST_SECONDS = 10;
const MINUTE = 60;

export interface ClockFace {
  readonly phase: "calm" | "soon" | "last" | "closed";
  /** Whole seconds until `moment`. */
  readonly left: number;
  /** When the bar closes; with a closed market, when it opens. */
  readonly moment: number;
  /** The number of the running bar, in regular hours. */
  readonly bar: number | null;
}

type Trading = Pick<MarketStatus, "isOpen" | "until">;

/** Null as long as nobody knows when the market is open. */
export function clockFace(now: number, market: Trading | undefined, sessions: SessionIndex): ClockFace | null {
  const trading = tradingAt(now, market, sessions);
  if (trading === null) return null;
  if (!trading.isOpen) return { phase: "closed", left: trading.until - now, moment: trading.until, bar: null };
  const start = now - (now % BAR_SECONDS);
  const moment = Math.min(start + BAR_SECONDS, trading.until);
  const left = moment - now;
  const phase = left <= LAST_SECONDS ? "last" : left <= SOON_SECONDS ? "soon" : "calm";
  return { phase, left, moment, bar: barNumber(sessions.at(now), start) };
}

/** The word of the server counts as long as it reaches; the page knows the calendar and need not wait for the next one. */
function tradingAt(now: number, market: Trading | undefined, sessions: SessionIndex): Trading | null {
  if (market !== undefined && now < market.until) return market;
  const session = sessions.at(now);
  if (session !== null) return { isOpen: true, until: session.close };
  const next = sessions.after(now);
  return next === null ? null : { isOpen: false, until: next.open };
}

export interface MinuteBlock {
  /** How full the block is, 1 to 0; while it moves, how full it will be at the end of this second. */
  readonly left: number;
  readonly isMoving: boolean;
}

/** The part of the last five minutes that belongs to one of them; minute 0 is the one before the bar closes. */
export function leftInMinute(left: number, minute: number): MinuteBlock {
  const seconds = left - minute * MINUTE;
  if (seconds <= 0) return { left: 0, isMoving: false };
  if (seconds >= MINUTE) return { left: 1, isMoving: false };
  return { left: (seconds - 1) / MINUTE, isMoving: true };
}
