/** Old prices stay on the screen, but never without a word. */

import { computed } from "@preact/signals";
import type { JSX } from "preact";
import { lastHeardMs, lastPriceMs } from "../net/line.ts";
import { connection, market, status } from "../state.ts";
import { lasting } from "./lasting.ts";

/** Shorter interruptions are over before one could read about them. */
const PATIENCE_MS = 3000;

const withSeconds = new Intl.DateTimeFormat(undefined, {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

const isCutOff = lasting(() => market.value !== null && connection.value !== "live", PATIENCE_MS);

/** The server has waited before it says this. */
const isSilent = computed(() => {
  const symbol = market.value?.symbol;
  const shown = symbol === undefined ? undefined : status.value?.markets[symbol];
  return shown !== undefined && shown.isOpen && shown.isStale;
});

/** Whether the prices on the screen are too old to act on. */
export const isStale = computed(() => isCutOff.value || isSilent.value);

/** Lies over the five-minute chart while its prices are old. */
export function StaleVeil(): JSX.Element | null {
  if (!isStale.value) return null;
  const since = (isCutOff.value ? lastHeardMs : lastPriceMs).value;
  return (
    <div class="stale-veil" role="status">
      {since === null ? "No live data" : `No live data since ${withSeconds.format(since)}`}
    </div>
  );
}
