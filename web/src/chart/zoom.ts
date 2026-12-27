/**
 * A zoom leaves the newest candle where it is, as long as it is in the picture. The library alone would keep the number
 * of empty places beside it: large candles would leave half of the chart empty, small ones no room for the orders.
 */

import type { IChartApi } from "lightweight-charts";
import type { ChartCore } from "./core.ts";
import { isFollowing } from "./writer.ts";

/** What the library answers to: the wheel and the touchpad, two fingers, and the mouse that pulls at the time axis. */
const INPUTS = ["wheel", "touchmove", "mousemove"] as const;

/** Works until the result is called. */
export function zoomAboutNewest(chart: IChartApi, onPaint: ChartCore["onPaint"]): () => void {
  const timeScale = chart.timeScale();
  const picture = () => ({
    spacing: timeScale.options().barSpacing,
    offset: timeScale.scrollPosition(),
    isFollowing: isFollowing(chart),
  });
  /** What the trader sees. Until the next paint there can be more than one zoom. */
  let painted = picture();
  const stop = onPaint(() => {
    painted = picture();
  });
  const correct = (): void => {
    const { spacing, offset } = picture();
    if (spacing === painted.spacing || !painted.isFollowing) return;
    timeScale.scrollToPosition(offset + painted.offset * (painted.spacing / spacing - 1), false);
  };
  // The window hears of an event after the library has answered to it.
  const ending = new AbortController();
  for (const type of INPUTS) window.addEventListener(type, correct, { passive: true, signal: ending.signal });
  return () => {
    ending.abort();
    stop();
  };
}
