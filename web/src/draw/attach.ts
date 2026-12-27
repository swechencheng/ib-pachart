/**
 * Puts the drawings onto the five-minute chart. The page loads this module after its first picture, and with it the
 * drawing library, which nothing else may import.
 */

import { computed, effect, untracked } from "@preact/signals";
import type { PriceChart } from "../chart/api.ts";
import { addKeyHandler, KeyOrder } from "../keys.ts";
import type { InstrumentInfo } from "../protocol.ts";
import { hours } from "../settings.ts";
import { connection, market } from "../state.ts";
import { createCommands } from "./commands.ts";
import { showControls } from "./controls.tsx";
import { drawingKeys } from "./keys.ts";
import { createLayer } from "./layer.ts";
import { createReport, type Report } from "./report.ts";
import type { Store } from "./store.ts";
import { storeFor } from "./stores.ts";

/** Call the result before the chart is removed. The drawings themselves live on, and so does what is unsaved. */
export function attachDrawings(chart: PriceChart): () => void {
  const report = createReport();
  const family = computed(() => market.value?.instrument.family);
  // ES and MES are one family: a switch between them does not even end a gesture.
  return effect(() => {
    void family.value;
    const instrument = market.peek()?.instrument;
    return instrument === undefined ? undefined : untracked(() => showFamily(chart, instrument, report));
  });
}

function showFamily(chart: PriceChart, { family, tickSize, decimals }: InstrumentInfo, report: Report): () => void {
  const store = storeFor({ family, tickSize, contractMonth: () => market.peek()?.contract.month ?? "" });
  const { book } = store;
  const layer = createLayer(chart, book, { hours: () => hours.peek(), grid: { tickSize, decimals }, report });
  const commands = createCommands(chart, layer, book);
  const stopKeys = addKeyHandler(KeyOrder.drawings, drawingKeys(commands));
  const hideControls = showControls(chart, { layer, book, commands });
  const stopFollowing = followServer(store);
  return () => {
    stopFollowing();
    hideControls();
    stopKeys();
    layer.dispose();
  };
}

/** Asks for the drawings now, and again whenever the server may have others: after a roll, or drawn on another page. */
function followServer(store: Store): () => void {
  const month = computed(() => market.value?.contract.month);
  const stopWatching = effect(() => {
    void month.value;
    if (connection.value === "live") untracked(store.refresh);
  });
  const listening = new AbortController();
  const { signal } = listening;
  const onVisibility = (): void => {
    if (!document.hidden) store.refresh();
  };
  document.addEventListener("visibilitychange", onVisibility, { signal });
  // A window that stands beside another one never goes out of sight.
  window.addEventListener("focus", store.refresh, { signal });
  return () => {
    stopWatching();
    listening.abort();
  };
}
