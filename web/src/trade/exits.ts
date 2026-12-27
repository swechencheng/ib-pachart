/** The stops and targets that end a position when nobody does anything. */

import type { Group, Leg } from "../protocol.ts";

export type ExitRole = "stop" | "target";

/** An order that is about to go or is lost has no future. */
const LEAVING: readonly Leg["status"][] = ["cancelling", "unknown"];
/** One that waits for its entry or is not at the exchange yet ends no position either, but it will. */
const IDLE: readonly Leg["status"][] = [...LEAVING, "held", "pending"];

/** While nobody knows what became of an order of a trade, the server leaves the whole trade alone. */
export function isInDoubt({ legs }: Group): boolean {
  return legs.some(({ status }) => status === "unknown");
}

export function workingExits(groups: readonly Group[], role: ExitRole): readonly Leg[] {
  return exitsOf(groups, role, IDLE);
}

/**
 * Where the exits of what is open are going to be: the price somebody has asked for counts before the one that still works. While
 * an entry waits for its rest, the broker holds the exits of what it has got; the desk counts on them all the same.
 */
export function aimsOf(groups: readonly Group[], role: ExitRole): readonly number[] {
  return exitsOf(groups, role, LEAVING).flatMap(({ asked, price }) => asked ?? price ?? []);
}

function exitsOf(groups: readonly Group[], role: ExitRole, without: readonly Leg["status"][]): readonly Leg[] {
  const counts = (leg: Leg): boolean => leg.role === role && !without.includes(leg.status) && leg.quantity > leg.filled;
  return groups.filter((group) => group.open > 0).flatMap((group) => group.legs.filter(counts));
}
