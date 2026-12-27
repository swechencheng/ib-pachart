/** Why the key of an entry is off, as a sentence. The desk would refuse the same, but only after the press. */

import { computed } from "@preact/signals";
import type { Side } from "../protocol.ts";
import { closingObjectionTo, stayingOf } from "../trade/closing.ts";
import {
  exitsObjection,
  limitObjection,
  opposedObjection,
  type Plan,
  reversalObjection,
  sizeObjection,
  targetObjection,
  wayObjection,
} from "../trade/entry_objection.ts";
import { excessOf, type Intent, isWayOut } from "../trade/intent.ts";
import type { KeyKind, Way } from "./names.ts";
import { lostObstacle, newTradeObstacle } from "./obstacles.ts";
import { painted } from "./painted.ts";
import type { Setup } from "./setups.ts";
import { shownGroups, shownPrice } from "./shown_contract.ts";

/** Why there is no setup for a key. */
const MISSING: Readonly<Record<KeyKind, string>> = {
  now: "There is no finished bar yet.",
  close: "The next bar has no trade yet.",
  market: "There is no quote right now.",
  price: "Choose a price first.",
};

/** What keeps every entry of this kind away. Neither the limits of the day nor the ticket may bar the way out. */
export function commonObstacle(intent: Intent): string {
  const closing = lostObstacle(shownGroups.value) || closingObjectionTo(intent, shownGroups.value);
  if (isWayOut(intent)) return painted.exitObstacle.value || closing;
  return newTradeObstacle.value || closing || painted.inputProblem.value;
}

/** Why the position cannot be turned around at the market, whatever the ticket says about opposite entries. */
export const reversalObstacle = computed<string>(() => {
  const side = (painted.position.value?.quantity ?? 0) > 0 ? -1 : 1;
  return commonObstacle("reverse") || objectionToPlan({ side, intent: "reverse", quantity: painted.quantity.value });
});

/** What keeps this key alone off. */
export function objectionTo(kind: KeyKind, way: Way, side: Side, intent: Intent, setup: Setup | null): string {
  if (kind === "price" && painted.priceProblem.value !== "") return painted.priceProblem.value;
  const plan = { side, intent, quantity: painted.quantity.value };
  const objection = objectionToPlan(plan);
  if (objection !== "") return objection;
  if (setup === null) return MISSING[kind];
  return kind === "now" || kind === "price" ? objectionToPrice(way, { ...plan, price: setup.entry }, setup.target) : "";
}

/** What counts wherever the entry gets in. */
export function objectionToPlan(plan: Omit<Plan, "price">): string {
  const [desk, symbol] = [painted.trade.value, painted.market.value?.symbol ?? ""];
  const most = desk?.limits.maxContracts ?? Infinity;
  const ofTrades = opposedObjection(plan, shownGroups.value) || reversalObjection(plan, shownGroups.value);
  return ofTrades || sizeObjection(plan, symbol, desk?.groups ?? [], most);
}

function objectionToPrice(way: Way, plan: Plan, target: number | null): string {
  const quote = plan.side === 1 ? painted.ask.value : painted.bid.value;
  const most = painted.trade.value?.limits.symbols[painted.market.value?.symbol ?? ""]?.maxChaseTicks ?? Infinity;
  if (plan.intent === "target") return targetObjection(plan, shownGroups.value, quote);
  const last = painted.lastPrice.value;
  const ofStop = (): string => stopObjection(plan, last, most) || wayObjection(plan, last, target, shownPrice);
  const ofMarket = way === "limit" ? limitObjection(plan, quote, most, shownPrice) : ofStop();
  return ofMarket || exitsObjection(plan, stayingOf(shownGroups.value), shownPrice);
}

/** The market moves on while a key shows its price. An entry may follow it for some ticks, the stop of a position may not. */
function stopObjection({ side, intent, price }: Plan, last: number | null, most: number): string {
  if (last === null) return "";
  const excess = excessOf("STP", side, price, last);
  const place = `${last === price ? "at" : last > price ? "above" : "below"} ${shownPrice(price)}`;
  if (isAgainstPosition(intent)) return excess < 0 ? "" : `The market is already ${place}.`;
  return excess > most ? `The market is already ${shownPrice(excess)} ${place}.` : "";
}

function isAgainstPosition(intent: Intent): boolean {
  return intent === "exit" || intent === "reverse";
}
