/** The five-minute chart: the one on which the trader works, and the ground for the layers of orders and drawings. */

import { computed } from "@preact/signals";
import { live } from "../data/live.ts";
import { barNumber } from "../data/sessions.ts";
import { hours, isBarCountShown, shownLevels } from "../settings.ts";
import { market } from "../state.ts";
import type { PriceChart } from "./api.ts";
import { showBarCount } from "./bar_count.ts";
import { appendCanvas } from "./canvas.ts";
import { createCore } from "./core.ts";
import { showLastPrice } from "./last_price.ts";
import { showLatestKey } from "./latest_key.ts";
import { showLevels } from "./levels.ts";
import { showReadout } from "./readout.tsx";
import { createTickScale } from "./scale.ts";
import { showSessions } from "./sessions.ts";
import { grid, textOf, tickSize } from "./units.ts";

/** Nine sessions. */
const BARS = 2500;

export interface FiveMinuteChart extends PriceChart {
  dispose(): void;
}

/** Fills `root`, a positioned element, and follows the data of the page until it is disposed. */
export function createFiveMinuteChart(root: HTMLElement, { isPhone }: { readonly isPhone: boolean }): FiveMinuteChart {
  const canvas = appendCanvas(root);
  const core = createCore(canvas, {
    role: { isMain: true, isPhone },
    source: live.bars["5m"],
    size: BARS,
    // The last one lies above the others.
    averages: [
      { frame: "1h", values: live.higher["1h"], isOwn: false },
      { frame: "15m", values: live.higher["15m"], isOwn: false },
      { frame: "5m", values: live.averages["5m"], isOwn: true },
    ],
    grid,
  });
  const { yOf, ticksAt, hold } = createTickScale(core.candles, tickSize);
  // From the bottom to the top.
  const stops = [
    showSessions(core, { sessions: live.sessions, hours }),
    showLevels(core, { levels: live.levels, shown: shownLevels, yOf, textOf }),
    showBarCount(core, { sessions: live.sessions, isShown: isBarCountShown, yOf }),
    showLastPrice(core, { market: live.store, shown: live.bars["5m"], hasCountdown: true, yOf, textOf }),
    showReadout(root, core, { name: nameOfChart(), numberOf, textOf, isCounted: isBarCountShown, isPhone }),
    showLatestKey(root, core),
  ];
  return {
    chart: core.chart,
    candles: core.candles,
    root,
    bars: core.bars,
    sessions: () => live.sessions.peek().all,
    yOf,
    ticksAt,
    onPaint: core.onPaint,
    holdScale: hold,
    dispose() {
      for (const stop of stops) stop();
      core.dispose();
      canvas.remove();
    },
  };
}

const nameOfChart = () => computed(() => `${market.value?.contract.name ?? ""} 5m`.trim());

const numberOf = (time: number): number | null => barNumber(live.sessions.peek().at(time), time);
