/** What the page knows about its own connection, besides `connection` in state.ts. `net/session.ts` writes it. */

import { computed, signal } from "@preact/signals";
import { watchedSymbol } from "../settings.ts";
import { hello } from "../state.ts";

/** The server has greeted this page and the connection is up, but it may have no chart yet. */
export const isGreeted = signal(false);
/** The server speaks another version than this page, and loading the page again has not helped. */
export const isMisfit = signal(false);
/** When the server last said something while the page was live, by the clock of the server. */
export const lastHeardMs = signal<number | null>(null);
/** When the last price of the symbol on the charts came, by the clock of the server. Null when nobody knows. */
export const lastPriceMs = signal<number | null>(null);

/** The symbol the trader has chosen, else the default. The charts follow as soon as its snapshot is there. */
export const wantedSymbol = computed<string | null>(() => {
  if (hello.value === null) return null;
  const { instruments, defaultSymbol } = hello.value;
  const chosen = instruments.find((instrument) => instrument.symbol === watchedSymbol.value);
  return chosen?.symbol ?? defaultSymbol;
});
