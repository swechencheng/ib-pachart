/**
 * Where a time stands on the five-minute chart. The bars of the chart count; before the first and after the last
 * one the calendar goes on, so that a line keeps its direction over breaks and weekends.
 */

import type { Logical, UTCTimestamp } from "lightweight-charts";
import type { PriceChart } from "../chart/api.ts";
import { indexAt } from "../data/bars.ts";
import type { Hours } from "../data/sessions.ts";
import { BAR_SECONDS, type Bar, type Session } from "../data/types.ts";
import { type BarCalendar, createCalendar } from "./calendar.ts";

/** So many bars can be in the list before they are on the chart. */
const BARS_AHEAD = 3;

/** Every answer is null while there are no bars. */
export interface TimeAxis {
  /** The position in the list of bars: below zero before the first one, beyond the length in the future. */
  indexOf(time: number): number | null;
  /** The start of the bar at a position. */
  timeOf(index: number): number | null;
  xOf(time: number): number | null;
  timeAt(x: number): number | null;
  /** The bar on the chart that is nearest to a time. */
  barNear(time: number): Bar | null;
}

export function createTimeAxis(chart: PriceChart, hours: () => Hours): TimeAxis {
  const calendar = latestCalendar(chart.sessions, hours);

  const indexOf = (time: number): number | null => {
    const { bars } = chart.bars;
    const [first, last] = [bars[0], bars.at(-1)];
    if (first === undefined || last === undefined) return null;
    const { numberOf } = calendar();
    if (time < first.time) return numberOf(time) - numberOf(first.time);
    if (time >= last.time) return bars.length - 1 + numberOf(time) - numberOf(last.time);
    return nearestIndex(bars, time);
  };

  const timeOf = (index: number): number | null => {
    const { bars } = chart.bars;
    const [first, last] = [bars[0], bars.at(-1)];
    if (first === undefined || last === undefined) return null;
    const { numberOf, timeOf: startOf } = calendar();
    if (index < 0) return startOf(numberOf(first.time) + index);
    return bars[index]?.time ?? startOf(numberOf(last.time) + index - (bars.length - 1));
  };

  /** The chart may hold only the newest bars, so its count starts later than ours. */
  const chartOffset = (): number | null => {
    const { bars } = chart.bars;
    const scale = chart.chart.timeScale();
    for (let index = bars.length - 1; index >= Math.max(0, bars.length - BARS_AHEAD); index -= 1) {
      const onChart = scale.timeToIndex((bars[index]?.time ?? 0) as UTCTimestamp);
      if (onChart !== null) return onChart - index;
    }
    return null;
  };

  return {
    indexOf,
    timeOf,
    xOf(time) {
      const [index, offset] = [indexOf(time), chartOffset()];
      if (index === null || offset === null) return null;
      return chart.chart.timeScale().logicalToCoordinate((index + offset) as Logical);
    },
    timeAt(x) {
      const [onChart, offset] = [chart.chart.timeScale().coordinateToLogical(x), chartOffset()];
      return onChart === null || offset === null ? null : timeOf(onChart - offset);
    },
    barNear(time) {
      const { bars } = chart.bars;
      const index = indexOf(time);
      return index === null ? null : (bars[Math.min(Math.max(index, 0), bars.length - 1)] ?? null);
    },
  };
}

/** Counting all sessions takes a moment, so it is done once per list of sessions and choice of hours. */
function latestCalendar(sessions: () => readonly Session[], hours: () => Hours): () => BarCalendar {
  let of: { readonly table: readonly Session[]; readonly hours: Hours } | null = null;
  let calendar = createCalendar([], "all");
  return () => {
    const wanted = { table: sessions(), hours: hours() };
    if (of?.table !== wanted.table || of.hours !== wanted.hours) {
      of = wanted;
      calendar = createCalendar(wanted.table, wanted.hours);
    }
    return calendar;
  };
}

/** For a time between the first and the last bar. */
function nearestIndex(bars: readonly Bar[], time: number): number {
  const next = indexAt(bars, time);
  const nextTime = bars[next]?.time ?? time;
  const before = bars[next - 1]?.time ?? time;
  if (nextTime === time) return next;
  return time < before + BAR_SECONDS || time - before <= nextTime - time ? next - 1 : next;
}
