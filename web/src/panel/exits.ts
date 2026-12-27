/** The stops and targets of the open position, and what they would bring. */

import { priceText } from "../format.ts";
import type { Group, InstrumentInfo, Leg, Position } from "../protocol.ts";
import { resultAt } from "../trade/lines.ts";
import { shortResult } from "./amounts.ts";

export type ExitRole = "stop" | "target";

/** An order that waits for its entry, is not at the exchange yet, is about to go or is lost ends no position. */
const IDLE: readonly Leg["status"][] = ["held", "pending", "cancelling", "unknown"];

/** The orders that end the position when nobody does anything. */
export function workingExits(groups: readonly Group[], role: ExitRole): readonly Leg[] {
  const works = (leg: Leg): boolean => leg.role === role && !IDLE.includes(leg.status) && leg.quantity > leg.filled;
  return groups.filter((group) => group.open > 0).flatMap((group) => group.legs.filter(works));
}

/** Where these orders are going to be: the price somebody has asked for counts before the one that still works. */
export function aimsOf(groups: readonly Group[], role: ExitRole): readonly number[] {
  return workingExits(groups, role).flatMap(({ asked, price }) => {
    const aim = asked ?? price;
    return aim === null ? [] : [aim];
  });
}

/** Whether every contract of the position has a stop. */
export function isProtected({ quantity }: Position, groups: readonly Group[]): boolean {
  return pricedExits(workingExits(groups, "stop")).reduce((sum, exit) => sum + exit.quantity, 0) >= Math.abs(quantity);
}

/** "stop 6903.50, −$23.75", "2 stops, −$47.50", "no stop"; "stop for 1 of 2" when some contracts have none. */
export function exitText(role: ExitRole, position: Position, groups: readonly Group[], instrument: InstrumentInfo): string {
  const exits = pricedExits(workingExits(groups, role));
  const covered = exits.reduce((sum, { quantity }) => sum + quantity, 0);
  if (covered === 0) return `no ${role}`;
  const size = Math.abs(position.quantity);
  if (role === "stop" && covered < size) return `stop for ${covered} of ${size}`;
  const side = Math.sign(position.quantity);
  const { average } = position;
  const result = exits.reduce(
    (sum, { quantity, price }) => sum + resultAt({ quantity: side * quantity, average }, price, instrument.tickValue),
    0,
  );
  const prices = new Set(exits.map(({ price }) => price));
  const [first = 0] = prices;
  const where = prices.size === 1 ? `${role} ${priceText(first, instrument)}` : `${prices.size} ${role}s`;
  return `${where}, ${shortResult(result)}`;
}

function pricedExits(legs: readonly Leg[]): readonly { readonly quantity: number; readonly price: number }[] {
  return legs.flatMap(({ price, asked, quantity, filled }) => {
    const known = price ?? asked;
    return known === null ? [] : [{ quantity: quantity - filled, price: known }];
  });
}

/** Where the stops go with "Break even": one tick beyond the average entry, which may lie between two ticks. The desk rounds the same way. */
export function breakEvenPrice({ quantity, average }: Position): number {
  return quantity > 0 ? Math.ceil(average) + 1 : Math.floor(average) - 1;
}
