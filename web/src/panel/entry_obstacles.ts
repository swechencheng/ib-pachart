/** Why the key of an entry is off, as a sentence. The desk would refuse the same, but only after the press. */

import { computed } from "@preact/signals";
import { CLOSING } from "../orders/objection.ts";
import type { Leg, Side } from "../protocol.ts";
import { aimsOf } from "../trade/exits.ts";
import { excessOf, type Intent } from "../trade/intent.ts";
import type { KeyKind, Way } from "./names.ts";
import { newTradeObstacle } from "./obstacles.ts";
import { painted } from "./painted.ts";
import type { Setup } from "./setups.ts";
import { contractsOn, isClosing, shownGroups, shownPrice } from "./shown_contract.ts";

/** What keeps every entry of this kind away. Neither the limits of the day nor the ticket may bar the way out. */
export function commonObstacle(intent: Intent): string {
  const closing = isClosing.value ? CLOSING : "";
  if (intent === "exit") return painted.exitObstacle.value || closing;
  return newTradeObstacle.value || closing || painted.inputProblem.value;
}

/** The desk turns a position around with one entry, and keeps that where the last stop of the position is. */
export const reversalObstacle = computed<string>(() => {
  const side = -Math.sign(painted.position.value?.quantity ?? 0);
  const lastStop = Math.max(...aimsOf(shownGroups.value, "stop").map((aim) => aim * side)) * side;
  const isReversal = (leg: Leg): boolean => leg.role === "entry" && leg.side === side && (leg.asked ?? leg.price) === lastStop;
  return shownGroups.value.some(({ legs }) => legs.some(isReversal)) ? "A reversal is already waiting." : "";
});

/** What keeps this key alone off. */
export function objectionTo(kind: KeyKind, way: Way, side: Side, intent: Intent, setup: Setup | null): string {
  if (kind === "price" && painted.priceProblem.value !== "") return painted.priceProblem.value;
  if (way === "limit" && isAgainstPosition(intent)) return "To take profit there, move the target.";
  if (intent === "reverse" && reversalObstacle.value !== "") return reversalObstacle.value;
  const [total, most] = [contractsOn(side) + painted.quantity.value, painted.trade.value?.limits.maxContracts ?? Infinity];
  if (intent !== "exit" && total > most) return `That would be ${total} contracts, the limit is ${most}.`;
  if (setup !== null) {
    const hasPrice = kind === "now" || kind === "price";
    return hasPrice ? objectionToPlace(way, side, intent, setup.entry) || objectionToExits(side, intent, setup) : "";
  }
  switch (kind) {
    case "now":
      return "There is no finished bar yet.";
    case "close":
      return "The next bar has no trade yet.";
    case "market":
      return "There is no quote right now.";
    case "price":
      return "Choose a price first.";
  }
}

function isAgainstPosition(intent: Intent): boolean {
  return intent === "exit" || intent === "reverse";
}

/** The market moves on while a key shows its price. An entry may follow it for some ticks, the stop of a position may not. */
function objectionToPlace(way: Way, side: Side, intent: Intent, price: number): string {
  const type = way === "limit" ? "LMT" : "STP";
  const market = type === "STP" ? painted.lastPrice.value : side === 1 ? painted.ask.value : painted.bid.value;
  if (market === null) return "";
  const excess = excessOf(type, side, price, market);
  const place = `${market === price ? "at" : market > price ? "above" : "below"} ${shownPrice(price)}`;
  if (isAgainstPosition(intent)) return excess < 0 ? "" : `The market is already ${place}.`;
  if (excess <= (painted.trade.value?.limits.maxChaseTicks ?? Infinity)) return "";
  const distance = shownPrice(excess);
  return type === "STP" ? `The market is already ${distance} ${place}.` : `The limit lies ${distance} beyond the market.`;
}

/** What the position has on the way to this price takes effect before the order would. */
function objectionToExits(side: Side, intent: Intent, { entry, stop, target }: Setup): string {
  if (stop !== null && (entry - stop) * side <= 0) return `The stop at ${shownPrice(stop)} comes first.`;
  if (target !== null && (target - entry) * side <= 0) return `The target at ${shownPrice(target)} comes first.`;
  if (!isAgainstPosition(intent)) return "";
  // Below zero a stop is nearer to the market than this price, and above zero it is further away.
  const groups = shownGroups.value.filter(({ open }) => open > 0);
  const places = aimsOf(groups, "stop").map((aim) => (aim - entry) * side);
  if (intent === "reverse") {
    const nearest = Math.min(...places);
    return nearest < 0 ? `The stop at ${shownPrice(entry + nearest * side)} comes first.` : "";
  }
  const [farthest, isBare] = [Math.max(...places), groups.some((group) => aimsOf([group], "stop").length === 0)];
  return isBare || places.length === 0 || farthest > 0 ? "" : `The stop is already at ${shownPrice(entry + farthest * side)}.`;
}
