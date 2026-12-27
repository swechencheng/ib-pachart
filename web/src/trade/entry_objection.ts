/**
 * Why the server would refuse an entry: sentences that are empty when it would not. It says so itself, but only after
 * the press.
 */

import type { Group, Leg, Side } from "../protocol.ts";
import { excessOf, type Intent } from "./intent.ts";

/** An entry that has not been sent. */
export interface Plan {
  readonly side: Side;
  readonly intent: Intent;
  readonly quantity: number;
  readonly price: number;
}

/** Ticks as the trader reads them. */
type TextOf = (ticks: number) => string;

/** An order that waits for its entry, is not at the exchange yet, is about to go or is lost ends no position. */
const IDLE: readonly Leg["status"][] = ["held", "pending", "cancelling", "unknown"];

/** What is open and what is ordered count together. `groups` are all trades of the symbol, those of an older contract as well. */
export function sizeObjection({ side, intent, quantity }: Plan, groups: readonly Group[], most: number): string {
  if (intent === "exit") return "";
  const own = groups.filter((group) => group.side === side);
  const total = own.reduce((sum, group) => sum + group.open + orderedIn(group), quantity);
  return total > most ? `That would be ${total} contracts, the limit is ${most}.` : "";
}

/** One entry turns a position around. The server keeps it where the last stop of the position is. */
export function reversalObjection({ side, intent }: Plan, groups: readonly Group[]): string {
  if (intent !== "reverse") return "";
  const lastStop = Math.max(...goalsOf(groups, "stop").map((goal) => goal * side)) * side;
  const isReversal = (leg: Leg): boolean => leg.role === "entry" && leg.side === side && goalOf(leg) === lastStop;
  return groups.some(({ legs }) => legs.some(isReversal)) ? "A reversal is already waiting." : "";
}

/** A limit beyond the market is filled at once. That is fine for some ticks and a mistake for more. */
export function limitObjection({ side, price }: Plan, quote: number | null, most: number, textOf: TextOf): string {
  const excess = quote === null ? 0 : excessOf("LMT", side, price, quote);
  return excess > most ? `The limit lies ${textOf(excess)} beyond the market.` : "";
}

/** What the position has on the way to the price takes effect before the order would. */
export function exitsObjection(plan: Plan, groups: readonly Group[], textOf: TextOf): string {
  const { side, intent, price } = plan;
  const direction = intent === "add" ? side : -side;
  /** How far the exits lie beyond the price, in the direction in which the position earns. */
  const leadsOf = (role: "stop" | "target"): readonly number[] => goalsOf(groups, role).map((goal) => (goal - price) * direction);
  const at = (lead: number): string => textOf(price + lead * direction);
  const stops = leadsOf("stop");
  if (intent === "exit") {
    const last = Math.min(...stops);
    const isBare = groups.some((group) => group.open > 0 && goalsOf([group], "stop").length === 0);
    return stops.length === 0 || isBare || last < 0 ? "" : `The stop is already at ${at(last)}.`;
  }
  const first = Math.max(...stops);
  if (first > 0 || (first === 0 && intent === "add")) return `The stop at ${at(first)} comes first.`;
  const target = Math.min(...leadsOf("target"));
  return intent === "add" && target <= 0 ? `The target at ${at(target)} comes first.` : "";
}

/** Where the stops or the targets of the open trades are going to be. */
function goalsOf(groups: readonly Group[], role: "stop" | "target"): readonly number[] {
  const open = groups.filter((group) => group.open > 0);
  const works = (leg: Leg): boolean => leg.role === role && !IDLE.includes(leg.status);
  return open.flatMap(({ legs }) => legs.filter(works)).flatMap((leg) => goalOf(leg) ?? []);
}

/** The price somebody has asked for counts before the one that still works. */
const goalOf = ({ asked, price }: Leg): number | null => asked ?? price;

function orderedIn({ legs }: Group): number {
  return legs.filter(({ role }) => role === "entry").reduce((sum, { quantity, filled }) => sum + quantity - filled, 0);
}
