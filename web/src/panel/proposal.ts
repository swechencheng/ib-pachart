import { computed, effect, untracked } from "@preact/signals";
import { useLayoutEffect } from "preact/hooks";
import { lastPrice, market } from "../state.ts";

const contractId = computed(() => (lastPrice.value === null ? null : (market.value?.contract.id ?? null)));

/**
 * A ticket that opens puts its first prices on the chart, once for each contract: what the trader clears afterwards
 * stays cleared. With the ticket its prices go away.
 */
export function useProposal(propose: () => void, clear: () => void): void {
  useLayoutEffect(() => {
    const stop = effect(() => {
      if (contractId.value !== null) untracked(propose);
    });
    return () => {
      stop();
      clear();
    };
  }, []);
}
