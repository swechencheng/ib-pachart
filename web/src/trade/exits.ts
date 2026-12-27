/** The stops and targets that end a position when nobody does anything. */

import type { Group, Leg } from "../protocol.ts";

export type ExitRole = "stop" | "target";

/** An order that waits for its entry, is not at the exchange yet, is about to go or is lost ends no position. */
const IDLE: readonly Leg["status"][] = ["held", "pending", "cancelling", "unknown"];

/** While nobody knows what became of an order of a trade, the server leaves the whole trade alone. */
export function isInDoubt({ legs }: Group): boolean {
  return legs.some(({ status }) => status === "unknown");
}

export function workingExits(groups: readonly Group[], role: ExitRole): readonly Leg[] {
  const works = (leg: Leg): boolean => leg.role === role && !IDLE.includes(leg.status) && leg.quantity > leg.filled;
  return groups.filter((group) => group.open > 0).flatMap((group) => group.legs.filter(works));
}

/** Where these orders are going to be: the price somebody has asked for counts before the one that still works. */
export function aimsOf(groups: readonly Group[], role: ExitRole): readonly number[] {
  return workingExits(groups, role).flatMap(({ asked, price }) => asked ?? price ?? []);
}
