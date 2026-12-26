/** A chart of the library with a time axis in the viewer's time zone. */

import {
  type ChartOptions,
  createChartEx,
  type DeepPartial,
  defaultHorzScaleBehavior,
  type IChartApi,
  type IHorzScaleBehavior,
  TickMarkType,
  type Time,
} from "lightweight-charts";
import { dayText, hourText, momentText, monthText, tickWeight, yearText } from "./local_time.ts";
import { type ChartRole, chartOptions } from "./look.ts";

const HOMEPAGE = "https://www.tradingview.com/";

type Points = Parameters<IHorzScaleBehavior<Time>["fillWeightsForPoints"]>[0];
type Weight = Points[number]["timeWeight"];

/** The library counts days in UTC. Only this one method knows about them. */
class LocalTimeBehavior extends defaultHorzScaleBehavior() {
  override fillWeightsForPoints(points: Points, startIndex: number): void {
    // `originalTime` is the number we gave; the other fields have different names in the production build.
    const timeAt = (index: number): number => Number(points[index]?.originalTime);
    for (let index = startIndex; index < points.length; index += 1) {
      const point = points[index];
      const time = timeAt(index);
      const previous = index > 0 ? timeAt(index - 1) : time - 1;
      if (point !== undefined) point.timeWeight = tickWeight(time, previous) as Weight;
    }
  }
}

function tickText(time: Time, type: TickMarkType): string {
  const seconds = Number(time);
  if (type === TickMarkType.Year) return yearText(seconds);
  if (type === TickMarkType.Month) return monthText(seconds);
  return type === TickMarkType.DayOfMonth ? dayText(seconds) : hourText(seconds);
}

/** `canvas` is the element the chart fills; `dispose` leaves it empty. */
export function createLocalChart(canvas: HTMLElement, role: ChartRole): { readonly chart: IChartApi; dispose(): void } {
  const look = chartOptions(role);
  const options: DeepPartial<ChartOptions> = {
    ...look,
    timeScale: { ...look.timeScale, tickMarkFormatter: tickText },
    localization: { timeFormatter: (time: Time) => momentText(Number(time)) },
  };
  const chart = createChartEx<Time, LocalTimeBehavior>(canvas, new LocalTimeBehavior(), options);
  const element = chart.chartElement();
  element.addEventListener("touchcancel", endTouch);
  hidePageFromLogo(element);
  return {
    chart,
    dispose() {
      element.removeEventListener("touchcancel", endTouch);
      chart.remove();
    },
  };
}

/** The library ignores a cancelled touch and then stumbles over the next one (its issue 2262), so tell it the touch has ended. */
function endTouch(event: TouchEvent): void {
  const { touches, targetTouches, changedTouches } = event;
  const lists = { touches: [...touches], targetTouches: [...targetTouches], changedTouches: [...changedTouches] };
  event.target?.dispatchEvent(new TouchEvent("touchend", { bubbles: true, cancelable: true, ...lists }));
}

/** The link of the logo is part of the licence. The name of this page that the library adds to it is not. */
function hidePageFromLogo(element: HTMLElement): void {
  const link = element.querySelector("a");
  if (link === null) return;
  link.href = HOMEPAGE;
  link.rel = "noopener noreferrer";
}
