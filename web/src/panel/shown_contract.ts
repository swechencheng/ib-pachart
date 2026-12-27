/** What the desk has in the contract on the charts, as painted. */

import { computed } from "@preact/signals";
import { priceText } from "../format.ts";
import type { Group, InstrumentInfo, Side } from "../protocol.ts";
import { hello } from "../state.ts";
import { painted } from "./painted.ts";

export function instrumentOf(symbol: string): InstrumentInfo | null {
  return hello.value?.instruments.find((instrument) => instrument.symbol === symbol) ?? null;
}

export const shownInstrument = computed<InstrumentInfo | null>(() => painted.market.value?.instrument ?? null);

/** A price as text, or a dash. */
export function shownPrice(ticks: number | null): string {
  const instrument = shownInstrument.value;
  return ticks === null || instrument === null ? "–" : priceText(ticks, instrument);
}

/** A trade of the desk in whatever symbol. */
export function groupOf(id: string): Group | null {
  return painted.trade.value?.groups.find((group) => group.id === id) ?? null;
}

/** Waiting and open ones. */
export const shownGroups = computed<readonly Group[]>(() => {
  const contractId = painted.market.value?.contract.id;
  return painted.trade.value?.groups.filter((group) => group.contractId === contractId) ?? [];
});

/** Open and ordered contracts of this side: what the limit of the account counts. Those of an older contract are among them. */
export function contractsOn(side: Side): number {
  const symbol = painted.market.value?.symbol;
  const groups = painted.trade.value?.groups.filter((group) => group.symbol === symbol && group.side === side) ?? [];
  const entries = groups.flatMap(({ legs }) => legs.filter(({ role }) => role === "entry"));
  const open = groups.reduce((sum, group) => sum + group.open, 0);
  return entries.reduce((sum, { quantity, filled }) => sum + quantity - filled, open);
}

export const isClosing = computed(() => shownGroups.value.some((group) => group.isClosing));
