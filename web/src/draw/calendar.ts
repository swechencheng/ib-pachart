/** Which five-minute bar a moment belongs to, over breaks, weekends and holidays, in the past and in the future. */

import type { Hours } from "../data/sessions.ts";
import { BAR_SECONDS, type Session } from "../data/types.ts";

const HOUR = 3600;
const WEEK = 7 * 24 * HOUR;
/** Summer time moves the opening by an hour. Half a day of play keeps the same weekday from counting twice. */
const PLAY = 12 * HOUR;
const WEEKS_BACK = 60;
const WEEKS_AHEAD = 30;
/** From the opening at 18:00 New York time to the end at 13:00 on a holiday, and to the regular hours at 9:30. */
const UNTIL_HOLIDAY_END = 19 * HOUR;
const UNTIL_REGULAR_HOURS = 15.5 * HOUR;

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
  if (hours === "all") return sessions.flatMap(tradedIn);
  return sessions
    .filter((session) => session.rthOpen < session.rthClose)
    .map(({ rthOpen, rthClose }) => ({ from: rthOpen, to: rthClose }));
}

/** A holiday belongs to the next session, which then has two evenings and a halt before the second one. */
function tradedIn({ open, close, rthOpen }: Session): readonly Stretch[] {
  const halt: Stretch = { from: open + UNTIL_HOLIDAY_END, to: rthOpen - UNTIL_REGULAR_HOURS };
  if (halt.to <= halt.from) return [{ from: open, to: close }];
  return [
    { from: open, to: halt.from },
    { from: halt.to, to: close },
  ];
}

/**
 * The server knows the hours of its bars and of some sessions to come. An old drawing can begin earlier and a long
 * one can end later: there the nearest week without a holiday repeats, and beyond that the clock counts.
 */
function withWeeksAround(known: readonly Stretch[]): readonly Stretch[] {
  const [first, last] = [known[0], known.at(-1)];
  if (first === undefined || last === undefined) return [{ from: 0, to: BAR_SECONDS }];
  const weeks = known.map(({ from: start }) =>
    known.filter(({ from }) => from > start - PLAY && from < start + WEEK - PLAY),
  );
  const mostBars = Math.max(...weeks.map(barsInAll));
  const fullWeeks = weeks.filter((week) => barsInAll(week) === mostBars);
  return [
    ...repeated(fullWeeks[0], -WEEKS_BACK, 0).filter(({ from }) => from < first.from - PLAY),
    ...known,
    ...repeated(fullWeeks.at(-1), 1, WEEKS_AHEAD).filter(({ from }) => from > last.from + PLAY),
  ];
}

const barsInAll = (stretches: readonly Stretch[]): number =>
  stretches.reduce((sum, stretch) => sum + barsIn(stretch), 0);

/** The same week again and again, `first` to `last` weeks later. */
function repeated(week: readonly Stretch[] = [], first: number, last: number): readonly Stretch[] {
  const weeks = Array.from({ length: last - first + 1 }, (_, index) => (first + index) * WEEK);
  return weeks.flatMap((later) => week.map(({ from, to }) => ({ from: from + later, to: to + later })));
}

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
