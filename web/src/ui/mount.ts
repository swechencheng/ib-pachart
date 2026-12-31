/** Puts the charts into their places and the layers on the five-minute chart. One that fails does not stop the others. */

import { effect, untracked } from "@preact/signals";
import type { PriceChart } from "../chart/api.ts";
import { reportOnce } from "../net/report.ts";
import { canTrade, notify } from "../state.ts";
import type { ShellParts } from "./parts.ts";

/** Takes away again what was put up. */
type Stop = () => void;

const nothing: Stop = () => {};
const NO_TOOLS = "The drawing tools could not be loaded. Load the page again to get them.";

export function mountMainChart(root: HTMLElement, parts: ShellParts, isPhone: boolean): Stop {
  return attempt("The chart could not be drawn. Load the page again.", () => {
    const chart = parts.createFiveMinuteChart(root, { isPhone });
    // A restart of the server can give or take the right to trade. The chart stays.
    const stopLayers = effect(() => (canTrade.value ? untracked(() => attachLayers(chart, parts, isPhone)) : undefined));
    return () => {
      stopLayers();
      chart.dispose();
    };
  });
}

export function mountSideChart(root: HTMLElement, parts: ShellParts, frame: "15m" | "1h"): Stop {
  return attempt(`The ${frame} chart could not be drawn. Load the page again.`, () => {
    const chart = parts.createSideChart(root, frame);
    return () => chart.dispose();
  });
}

function attachLayers(chart: PriceChart, parts: ShellParts, isPhone: boolean): Stop {
  const noOrders = "The orders cannot be shown on the chart. The panel lists them. Load the page again.";
  const stopOrders = attempt(noOrders, () => parts.attachOrders(chart, { isPhone }));
  const stopDrawings = isPhone ? nothing : attachDrawingsLater(chart, parts); // a phone has no room for the tools
  return () => {
    stopDrawings();
    stopOrders();
  };
}

/** The tools come after the first picture. Their room is kept free from the start, so that nothing moves when they arrive. */
function attachDrawingsLater(chart: PriceChart, parts: ShellParts): Stop {
  let isWanted = true;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stop = nothing;
  const load = async (): Promise<void> => {
    try {
      const { attachDrawings } = await parts.loadDrawings();
      if (isWanted) stop = attachDrawings(chart);
    } catch (error: unknown) {
      keepRoom(chart, false);
      complain(NO_TOOLS, error);
    }
  };
  const stopWaiting = chart.onPaint(() => {
    if (timer !== undefined || chart.bars.bars.length === 0) return;
    timer = setTimeout(() => {
      stopWaiting();
      void load();
    });
  });
  keepRoom(chart, true);
  return () => {
    isWanted = false;
    clearTimeout(timer);
    stopWaiting();
    stop();
    keepRoom(chart, false);
  };
}

function keepRoom({ root }: PriceChart, hasTools: boolean): void {
  root.dataset["tools"] = String(hasTools);
}

function attempt(words: string, start: () => Stop): Stop {
  try {
    return start();
  } catch (error: unknown) {
    complain(words, error);
    return nothing;
  }
}

function complain(words: string, error: unknown): void {
  reportOnce(words, error);
  notify("warn", words);
}
