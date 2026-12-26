/** Older bars come into the chart when the trader gets near its left end, and leave when he is back at the market. */

import type { IChartApi } from "lightweight-charts";
import type { WindowBars } from "./window.ts";

const CHECK_AFTER_MS = 80;
/** Load more when fewer bars than this are left of the picture. */
const ENOUGH = 150;

/** The library keeps the picture still while bars come and go on the left. Returns the function that stops it. */
export function loadOlderBars(chart: IChartApi, bars: WindowBars): () => void {
  const timeScale = chart.timeScale();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const check = (): void => {
    timer = undefined;
    const left = timeScale.getVisibleLogicalRange()?.from;
    if (left === undefined) return;
    if (left < ENOUGH) bars.grow();
    else if (bars.bars.length > 2 * bars.size && left - ENOUGH > bars.bars.length - bars.size) bars.shrink();
  };
  // The library calls this in the middle of its own work: change nothing now.
  const onRange = (): void => {
    timer ??= setTimeout(check, CHECK_AFTER_MS);
  };
  timeScale.subscribeVisibleLogicalRangeChange(onRange);
  return () => {
    timeScale.unsubscribeVisibleLogicalRangeChange(onRange);
    clearTimeout(timer);
  };
}
