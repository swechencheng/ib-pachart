/** The prices of yesterday and today that traders watch. */

import { indexAt } from "./bars.ts";
import type { SessionIndex } from "./sessions.ts";
import type { Bar, Session } from "./types.ts";

export const LEVEL_NAMES = [
  "yesterdayHigh",
  "yesterdayLow",
  "yesterdayClose",
  "todayHigh",
  "todayLow",
  "todayOpen",
] as const;
export type LevelName = (typeof LEVEL_NAMES)[number];

export interface Level {
  readonly name: LevelName;
  readonly price: number;
  /** The start of the bar that made it. */
  readonly since: number;
}

/**
 * `shown` are the bars on the chart; `newest` is the time of the newest bar of all hours, which decides what
 * "today" is: before the stock market opens, a chart of the regular hours has no levels of today.
 */
export function dayLevels(shown: readonly Bar[], sessions: SessionIndex, newest: number | null): readonly Level[] {
  const today = newest === null ? null : sessions.at(newest);
  if (today === null) return [];
  const start = indexAt(shown, today.open);
  const lastBefore = shown[start - 1];
  const yesterday = lastBefore === undefined ? null : sessions.at(lastBefore.time);
  return [...levelsOfYesterday(shown, yesterday, start), ...levelsOfToday(shown.slice(start))];
}

function levelsOfYesterday(shown: readonly Bar[], session: Session | null, end: number): readonly Level[] {
  if (session === null) return [];
  const bars = shown.slice(indexAt(shown, session.open), end);
  const [high, low, last] = [highest(bars), lowest(bars), bars.at(-1)];
  if (high === undefined || low === undefined || last === undefined) return [];
  return [
    { name: "yesterdayHigh", price: high.high, since: high.time },
    { name: "yesterdayLow", price: low.low, since: low.time },
    { name: "yesterdayClose", price: last.close, since: last.time },
  ];
}

function levelsOfToday(bars: readonly Bar[]): readonly Level[] {
  const [high, low, first] = [highest(bars), lowest(bars), bars[0]];
  if (high === undefined || low === undefined || first === undefined) return [];
  return [
    { name: "todayHigh", price: high.high, since: high.time },
    { name: "todayLow", price: low.low, since: low.time },
    { name: "todayOpen", price: first.open, since: first.time },
  ];
}

/** The first bar that reached the high. */
function highest(bars: readonly Bar[]): Bar | undefined {
  return bars.reduce<Bar | undefined>((best, bar) => (best === undefined || bar.high > best.high ? bar : best), undefined);
}

function lowest(bars: readonly Bar[]): Bar | undefined {
  return bars.reduce<Bar | undefined>((best, bar) => (best === undefined || bar.low < best.low ? bar : best), undefined);
}
