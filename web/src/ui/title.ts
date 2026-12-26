/** The title of the page: the price next to the symbol, for a glance at the tabs of the browser. */

import { computed, effect, untracked } from "@preact/signals";
import { priceText } from "../format.ts";
import { paced } from "../net/paced.ts";
import { lastPrice, market, trade } from "../state.ts";
import { isStale } from "./stale.tsx";

const PAUSE_MS = 1000;
const NAME = "pachart";

const title = computed<string>(() => {
  if (market.value === null || lastPrice.value === null) return NAME;
  const { symbol, instrument } = market.value;
  const text = isStale.value ? `${symbol}, no live data` : `${priceText(lastPrice.value, instrument)} ${symbol}`;
  return trade.value?.account === "real" ? `REAL ${text}` : text;
});

/** Keeps the title right from now on. Returns the function that ends it. */
export function followTitle(): () => void {
  const write = paced(PAUSE_MS, () => {
    document.title = title.peek();
  });
  const stop = effect(() => {
    void title.value;
    untracked(write);
  });
  return () => {
    stop();
    write.cancel();
  };
}
