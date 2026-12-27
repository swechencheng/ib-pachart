/** Which part of the bars is in the picture. What a trader looks at in the past stays there while the bars change. */

import type { IChartApi } from "lightweight-charts";
import { indexAt } from "../data/bars.ts";
import type { Bar } from "../data/types.ts";
import type { ChartCore } from "./core.ts";

export interface View {
  /** Brings the newest bar so many places away from the right edge. */
  scrollTo(position: number): void;
  /** Runs `change`, after which the chart has the bars `after` in place of `before`, and keeps the picture still. */
  hold(before: readonly Bar[], after: readonly Bar[], change: () => void): void;
}

/** Whether the newest bar is in the picture. Then the library keeps it at its place while bars are added. */
export function isFollowing(chart: IChartApi): boolean {
  return isNewestShown(chart.timeScale().scrollPosition());
}

const isNewestShown = (position: number): boolean => position > -1;

/**
 * The library measures the place of the picture from the newest bar and copes with bars that are added at one end. Bars
 * that come in between would shift what a trader looks at: `hold` puts the bar at the right edge back to where it was.
 */
export function createView(chart: IChartApi, onPaint: ChartCore["onPaint"]): View {
  const timeScale = chart.timeScale();
  /** The library scrolls only when it paints. Until then it tells the old place, and more bars may come. */
  let planned: number | null = null;
  onPaint(() => {
    planned = null;
  });
  const scrollTo = (position: number): void => {
    planned = position;
    timeScale.scrollToPosition(position, false);
  };
  return {
    scrollTo,
    hold(before, after, change) {
      const position = planned ?? timeScale.scrollPosition();
      const edge = before.length - 1 + position;
      const anchor = isNewestShown(position) ? undefined : before[Math.floor(edge)];
      change();
      if (anchor === undefined) return;
      const next = indexAt(after, anchor.time) + (edge % 1) - (after.length - 1);
      // Nothing is done when the picture is there already, because that would disturb a drag.
      if (planned !== null || Math.abs(next - timeScale.scrollPosition()) > 0.01) scrollTo(next);
    },
  };
}
