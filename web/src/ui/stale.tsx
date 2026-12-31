/** Old prices stay on the screen, but never without a word. */

import { computed } from "@preact/signals";
import type { JSX } from "preact";
import { arePricesComing, lastHeardMs, lastPriceMs } from "../net/line.ts";
import { connection, market, marketStatus } from "../state.ts";
import { lasting } from "./lasting.ts";

/** Shorter interruptions are over before one could read about them. */
export const PATIENCE_MS = 3000;

const withSeconds = new Intl.DateTimeFormat(undefined, {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

/** A closed market has none that could be missing. */
const arePricesMissing = computed(() => marketStatus.value?.isOpen === true && !arePricesComing.value);

/** The page has lost the server, or the server the prices. */
const isCutOff = lasting(() => market.value !== null && (connection.value !== "live" || arePricesMissing.value), PATIENCE_MS);

/** The gateway is there, but silent. The server has waited before it says this. */
const isSilent = computed(() => marketStatus.value?.isOpen === true && marketStatus.value.isStale);

/** Whether the prices on the screen are too old to act on. */
export const isStale = computed(() => isCutOff.value || isSilent.value);

/** Lies over the five-minute chart while its prices are old. */
export function StaleVeil(): JSX.Element | null {
  if (!isStale.value) return null;
  const since = (arePricesMissing.value ? lastPriceMs : lastHeardMs).value;
  return (
    <div class="stale-veil" role="status">
      {since === null ? "No live data" : `No live data since ${withSeconds.format(since)}`}
    </div>
  );
}
