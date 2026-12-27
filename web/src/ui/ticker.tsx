/** The last price and how far it has gone since yesterday. A tick changes the two texts and nothing else. */

import { computed } from "@preact/signals";
import type { JSX } from "preact";
import { indexAt } from "../data/bars.ts";
import { live } from "../data/live.ts";
import { changeText, priceText } from "../format.ts";
import { lastPrice, market } from "../state.ts";
import { isStale } from "./stale.tsx";

/** The last trade before today's session, whatever hours the charts show. */
const previousClose = computed<number | null>(() => {
  const newest = live.lastBar.value;
  const today = newest === null ? null : live.sessions.value.at(newest.time);
  if (today === null) return null;
  const { bars } = live.store;
  return bars[indexAt(bars, today.open) - 1]?.close ?? null;
});

const change = computed<number | null>(() => {
  if (lastPrice.value === null || previousClose.value === null) return null;
  return lastPrice.value - previousClose.value;
});

const priceLabel = computed(() => labelOf(lastPrice.value, priceText));
const changeLabel = computed(() => labelOf(change.value, changeText));
const direction = computed(() => Math.sign(change.value ?? 0));

export function Ticker(): JSX.Element {
  return (
    <div class="ticker" data-old={isStale.value}>
      <span class="ticker-price">{priceLabel}</span>
      <Change />
    </div>
  );
}

function Change(): JSX.Element {
  const color = direction.value > 0 ? " gain" : direction.value < 0 ? " loss" : "";
  return (
    <span class={`ticker-change${color}`} title="Since the last trade before today's session">
      {changeLabel}
    </span>
  );
}

function labelOf(ticks: number | null, write: typeof priceText): string {
  const instrument = market.value?.instrument;
  return ticks === null || instrument === undefined ? "" : write(ticks, instrument);
}
