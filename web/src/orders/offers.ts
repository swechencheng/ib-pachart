/** What an order of either side means at the price that is being chosen, and why it cannot be sent. */

import { computed, type ReadonlySignal } from "@preact/signals";
import { priceText } from "../format.ts";
import type { Side } from "../protocol.ts";
import { isReversing } from "../settings.ts";
import { ask, bid, draftPrice, lastPrice, market, position, trade } from "../state.ts";
import { quantityNow } from "../trade/actions.ts";
import { closingObjectionTo, stayingOf } from "../trade/closing.ts";
import {
  exitsObjection,
  limitObjection,
  opposedObjection,
  type Plan,
  reversalObjection,
  sizeObjection,
  targetObjection,
} from "../trade/entry_objection.ts";
import { intentOf, isWayOut, orderTypeAt } from "../trade/intent.ts";
import type { Offer } from "./draft_rows.ts";
import { exitObstacle, obstacle } from "./readiness.ts";

interface Way {
  /** Why no order of this side can be sent, whatever its price. */
  readonly barrier: ReadonlySignal<string>;
  readonly offer: ReadonlySignal<Offer>;
}

const groups = computed(() => trade.value?.groups ?? []);
/** The trades in the contract on the chart; the desk may have others in an older one and in other symbols. */
export const shownGroups = computed(() => groups.value.filter(({ contractId }) => contractId === market.value?.contract.id));
const staying = computed(() => stayingOf(shownGroups.value));

const [buying, selling] = [wayOf(1), wayOf(-1)];

export const buyOffer: ReadonlySignal<Offer> = buying.offer;
export const sellOffer: ReadonlySignal<Offer> = selling.offer;

/** Whether there is a price at which an order could be sent. */
export const canOrder = computed(() => buying.barrier.value === "" || selling.barrier.value === "");

function wayOf(side: Side): Way {
  // Signals of their own: they change now and then, the price they follow all the time.
  const type = computed(() => orderTypeAt(side, draftPrice.value ?? 0, lastPrice.value ?? 0));
  const intent = computed(() => intentOf(side, position.value?.quantity ?? 0, isReversing.value, type.value === "LMT"));
  const barrier = computed(() => {
    const general = isWayOut(intent.value) ? exitObstacle.value : obstacle.value;
    return general || closingObjectionTo(intent.value, shownGroups.value);
  });
  const objection = computed(() => objectionAt(side, { intent: intent.value, type: type.value }));
  const offer = computed<Offer>(() => ({ type: type.value, intent: intent.value, obstacle: barrier.value || objection.value }));
  return { barrier, offer };
}

/** What speaks against an entry wherever it gets in. */
export function objectionToPlan(plan: Omit<Plan, "price">): string {
  const [shown, limits] = [market.value, trade.value?.limits];
  if (shown === null || limits === undefined) return "";
  return (
    opposedObjection(plan, shownGroups.value) ||
    reversalObjection(plan, shownGroups.value) ||
    sizeObjection(plan, shown.symbol, groups.value, limits.maxContracts)
  );
}

/** What speaks against an order of this kind at the chosen price. */
function objectionAt(side: Side, { intent, type }: Pick<Offer, "intent" | "type">): string {
  const [price, shown, limits] = [draftPrice.value, market.value, trade.value?.limits];
  if (price === null || shown === null || limits === undefined) return "";
  const plan: Plan = { side, intent, quantity: quantityNow(), price };
  const quote = side === 1 ? ask.value : bid.value;
  if (intent === "target") return targetObjection(plan, shownGroups.value, quote);
  const textOf = (ticks: number): string => priceText(ticks, shown.instrument);
  return (
    objectionToPlan(plan) ||
    (type === "LMT" ? limitObjection(plan, quote, limits.symbols[shown.symbol]?.maxChaseTicks ?? Infinity, textOf) : "") ||
    exitsObjection(plan, staying.value, textOf)
  );
}
