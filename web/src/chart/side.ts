/** The two longer charts beside the five-minute chart. They show where the market comes from and stay quiet. */

import { live } from "../data/live.ts";
import { appendCanvas } from "./canvas.ts";
import { createCore } from "./core.ts";
import { showLastPrice } from "./last_price.ts";
import { createTickScale } from "./scale.ts";
import { grid, textOf, tickSize } from "./units.ts";

const BARS = 300;

/** Fills `root`, a positioned element, and follows the data of the page until it is disposed. */
export function createSideChart(root: HTMLElement, frame: "15m" | "1h"): { dispose(): void } {
  const canvas = appendCanvas(root);
  const core = createCore(canvas, {
    role: { isMain: false, isPhone: false },
    source: live.bars[frame],
    size: BARS,
    averages: [{ frame, values: live.averages[frame], isOwn: true }],
    grid,
  });
  const { yOf } = createTickScale(core.candles, tickSize);
  const stopPrice = showLastPrice(core, { market: live.store, shown: live.bars["5m"], hasCountdown: false, yOf, textOf });
  const name = appendName(root, frame);
  return {
    dispose() {
      stopPrice();
      name.remove();
      core.dispose();
      canvas.remove();
    },
  };
}

function appendName(root: HTMLElement, text: string): HTMLElement {
  const place = document.createElement("div");
  place.className = "readout";
  const name = document.createElement("strong");
  name.textContent = text;
  place.append(name);
  root.append(place);
  return place;
}
