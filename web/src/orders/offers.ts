/** What an order of either side means at the price that is being chosen, and why it cannot be sent. */

import { computed, type ReadonlySignal } from "@preact/signals";
import type { Side } from "../protocol.ts";
import { isReversing } from "../settings.ts";
import { draftPrice, lastPrice, market, position, trade } from "../state.ts";
import { intentOf, orderTypeAt } from "../trade/intent.ts";
import type { Offer } from "./draft_rows.ts";
import { CLOSING } from "./objection.ts";
import { exitObstacle, obstacle } from "./readiness.ts";

interface Way {
  /** Why no order of this side can be sent, whatever its price. */
  readonly barrier: ReadonlySignal<string>;
  readonly offer: ReadonlySignal<Offer>;
}

const isClosing = computed(() => {
  const contractId = market.value?.contract.id;
  return trade.value?.groups.some((group) => group.isClosing && group.contractId === contractId) ?? false;
});

const [buying, selling] = [wayOf(1), wayOf(-1)];

export const buyOffer: ReadonlySignal<Offer> = buying.offer;
export const sellOffer: ReadonlySignal<Offer> = selling.offer;

/** Whether there is a price at which an order could be sent. */
export const canOrder = computed(() => buying.barrier.value === "" || selling.barrier.value === "");

function wayOf(side: Side): Way {
  // Signals of their own: they change now and then, the price they follow all the time.
  const type = computed(() => orderTypeAt(side, draftPrice.value ?? 0, lastPrice.value ?? 0));
  const intent = computed(() => intentOf(side, position.value?.quantity ?? 0, isReversing.value));
  const barrier = computed(() => {
    const general = intent.value === "exit" ? exitObstacle.value : obstacle.value;
    return general || (isClosing.value ? CLOSING : "");
  });
  const offer = computed<Offer>(() => {
    const isAgainstPosition = intent.value === "exit" || intent.value === "reverse";
    const objection = isAgainstPosition && type.value === "LMT" ? "To take profit there, move the target." : "";
    return { type: type.value, intent: intent.value, obstacle: barrier.value || objection };
  });
  return { barrier, offer };
}
