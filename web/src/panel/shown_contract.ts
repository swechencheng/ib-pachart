/** What the desk has in the contract on the charts, as painted. */

import { computed } from "@preact/signals";
import type { Group, InstrumentInfo } from "../protocol.ts";
import { painted } from "./painted.ts";

export const shownInstrument = computed<InstrumentInfo | null>(() => painted.market.value?.instrument ?? null);

/** Waiting and open ones. */
export const shownGroups = computed<readonly Group[]>(() => {
  const contractId = painted.market.value?.contract.id;
  return painted.trade.value?.groups.filter((group) => group.contractId === contractId) ?? [];
});

export const isClosing = computed(() => shownGroups.value.some((group) => group.isClosing));
