import { computed, effect, untracked } from "@preact/signals";
import { useLayoutEffect } from "preact/hooks";
import { painted } from "./painted.ts";

/**
 * The contract that is painted, because what stands in the way of a proposal is painted too: for a moment after a
 * change of the symbol it is still that of the one before.
 */
const contractId = computed(() => (painted.lastPrice.value === null ? null : (painted.market.value?.contract.id ?? null)));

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
