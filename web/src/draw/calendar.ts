/** Which five-minute bar a moment belongs to, over breaks, weekends and holidays, in the past and in the future. */

import type { Hours } from "../data/sessions.ts";
import { BAR_SECONDS, type Session } from "../data/types.ts";

const WEEK = 7 * 24 * 3600;
/** Summer time moves the opening by an hour. Half a day of play keeps the same weekday from counting twice. */
const PLAY = 12 * 3600;
const WEEKS_BACK = 52;
const WEEKS_AHEAD = 26;

export interface BarCalendar {
  /** The number of the bar that holds `time`. A time in a break belongs to the nearest bar. */
  numberOf(time: number): number;
  /** The start of the bar with this number. */
  timeOf(number: number): number;
}

/** Hours without a break: a bar starts every five minutes. `to` is not part of them. */
interface Stretch {
  readonly from: number;
  readonly to: number;
}

/** The numbers have no meaning of their own, only their differences do. */
export function createCalendar(sessions: readonly Session[], hours: Hours): BarCalendar {
  const stretches = withWeeksAround(stretchesOf(sessions, hours));
  let bars = 0;
  const firstNumbers = stretches.map((stretch) => {
    const first = bars;
    bars += barsIn(stretch);
    return first;
  });

  const starts = stretches.map(({ from }) => from);
  const startOf = (index: number): number => starts[index] ?? 0;
  const firstOf = (index: number): number => firstNumbers[index] ?? 0;
  const timeOf = (number: number): number => {
    const index = Math.max(0, lastAtOrBefore(firstNumbers, number));
    return startOf(index) + (number - firstOf(index)) * BAR_SECONDS;
  };
  return {
    timeOf,
    numberOf(time) {
      const index = Math.max(0, lastAtOrBefore(starts, time));
      const number = firstOf(index) + Math.floor((time - startOf(index)) / BAR_SECONDS);
      const next = firstNumbers[index + 1];
      if (next === undefined || number < next) return number;
      return time - timeOf(next - 1) <= startOf(index + 1) - time ? next - 1 : next;
    },
  };
}

const barsIn = ({ from, to }: Stretch): number => Math.ceil((to - from) / BAR_SECONDS);

function stretchesOf(sessions: readonly Session[], hours: Hours): readonly Stretch[] {
  if (hours === "all") return sessions.map(({ open, close }) => ({ from: open, to: close }));
  return sessions
    .filter((session) => session.rthOpen < session.rthClose)
    .map(({ rthOpen, rthClose }) => ({ from: rthOpen, to: rthClose }));
}

/**
 * The server knows the hours of its bars and of some sessions to come. An old drawing can begin earlier and a long
 * one can end later: there the first and the last week repeat, and beyond that the clock counts.
 */
function withWeeksAround(known: readonly Stretch[]): readonly Stretch[] {
  const [first, last] = [known[0], known.at(-1)];
  if (first === undefined || last === undefined) return [{ from: 0, to: BAR_SECONDS }];
  const firstWeek = known.filter(({ from }) => from < first.from + WEEK - PLAY);
  const lastWeek = known.filter(({ from }) => from > last.from - WEEK + PLAY);
  return [
    ...weeks(WEEKS_BACK).flatMap((count) => moved(firstWeek, (count - WEEKS_BACK) * WEEK)),
    ...known,
    ...weeks(WEEKS_AHEAD).flatMap((count) => moved(lastWeek, (count + 1) * WEEK)),
  ];
}

const weeks = (count: number): readonly number[] => Array.from({ length: count }, (_, index) => index);

const moved = (stretches: readonly Stretch[], seconds: number): readonly Stretch[] =>
  stretches.map(({ from, to }) => ({ from: from + seconds, to: to + seconds }));

/** The index of the last value that is not above `limit`, -1 when there is none. `values` ascend. */
function lastAtOrBefore(values: readonly number[], limit: number): number {
  let low = 0;
  let high = values.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if ((values[middle] ?? 0) <= limit) low = middle + 1;
    else high = middle;
  }
  return low - 1;
}
