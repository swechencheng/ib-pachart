/** Turns snapshots and live messages into the state of the page. */

import { batch } from "@preact/signals";
import { toBar, unpackBars } from "../data/bars.ts";
import { live } from "../data/live.ts";
import { SessionIndex } from "../data/sessions.ts";
import type { Live, Snap } from "../protocol.ts";
import { ask, bid, connection, draftPair, draftPrice, hello, lastPrice, market, pad, preview, status } from "../state.ts";
import { lastPriceMs } from "./line.ts";
import { reportOnce } from "./report.ts";

/** Everything changes in one step. A damaged snapshot throws before anything has changed. */
export function showSnapshot(message: Snap): void {
  const { symbol, contract, roll } = message;
  const instrument = hello.peek()?.instruments.find((item) => item.symbol === symbol);
  if (instrument === undefined) throw new Error(`a snapshot of the unknown symbol ${symbol}`);
  const bars = unpackBars(message.bars);
  const sessions = new SessionIndex(message.sessions);
  const isSameContract = market.peek()?.contract.id === contract.id;
  batch(() => {
    if (!isSameContract) forgetDrafts();
    market.value = { symbol, instrument, contract, roll };
    bid.value = message.bid;
    ask.value = message.ask;
    pad.value = message.signal;
    lastPrice.value = bars.at(-1)?.close ?? null;
    lastPriceMs.value = status.peek()?.markets[symbol]?.isStale === true ? null : message.nowMs;
    connection.value = "live";
    live.sessions.value = sessions;
    tellCharts(() => live.store.reset(bars, isSameContract));
  });
}

export function showChanges({ nowMs, bars, quote, signal }: Live): void {
  batch(() => {
    if (quote !== undefined) [bid.value, ask.value] = quote;
    if (signal !== undefined) pad.value = signal;
    if (bars !== undefined) {
      tellCharts(() => live.store.put(bars.map(toBar)));
      lastPrice.value = live.store.bars.at(-1)?.close ?? null;
    }
    if (quote !== undefined || bars !== undefined) lastPriceMs.value = nowMs;
  });
}

/** Prices that were being set up belong to their contract. */
function forgetDrafts(): void {
  preview.value = null;
  draftPrice.value = null;
  draftPair.value = null;
}

/** The store tells the charts at once. One that fails must not stop the prices. */
function tellCharts(change: () => void): void {
  try {
    change();
  } catch (error: unknown) {
    reportOnce("a chart cannot follow the bars", error);
  }
}
