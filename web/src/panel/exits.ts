/** The stops and targets of the open position, and what they would bring. */

import { priceText, resultText } from "../format.ts";
import type { Group, InstrumentInfo, Leg, Position } from "../protocol.ts";
import { resultAt } from "../trade/lines.ts";

export type ExitRole = "stop" | "target";

/** The orders that end the position when nobody does anything. */
export function workingExits(groups: readonly Group[], role: ExitRole): readonly Leg[] {
  const works = ({ status }: Leg): boolean => status !== "held" && status !== "unknown";
  return groups
    .filter((group) => group.open > 0)
    .flatMap((group) => group.legs.filter((leg) => leg.role === role && works(leg) && leg.quantity > leg.filled));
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
  return `${where}, ${resultText(result)}`;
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
