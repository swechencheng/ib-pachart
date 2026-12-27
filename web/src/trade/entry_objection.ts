/**
 * Why the server would refuse an entry: sentences that are empty when it would not. It says so itself, but only after
 * the press. The panel has one line for them, about 48 characters.
 */

import type { Group, Leg, Side } from "../protocol.ts";
import { aimsOf, type ExitRole, isInDoubt } from "./exits.ts";
import { excessOf, type Intent, isWayOut } from "./intent.ts";

/** An entry that has not been sent. */
export interface Plan {
  readonly side: Side;
  readonly intent: Intent;
  readonly quantity: number;
  readonly price: number;
}

/** Ticks as the trader reads them. */
type TextOf = (ticks: number) => string;

const IN_DOUBT = "It is not known what became of an order.";

/**
 * What is open and what is ordered count together, in all symbols: of each the contracts of its larger side. `groups` are
 * all trades of the desk.
 */
export function sizeObjection(
  { side, intent, quantity }: Omit<Plan, "price">,
  symbol: string,
  groups: readonly Group[],
  most: number,
): string {
  if (isWayOut(intent)) return "";
  const others = new Set(groups.map((group) => group.symbol).filter((other) => other !== symbol));
  const elsewhere = [...others].reduce((sum, other) => sum + Math.max(contractsOf(groups, other, 1), contractsOf(groups, other, -1)), 0);
  const here = Math.max(contractsOf(groups, symbol, side) + quantity, contractsOf(groups, symbol, side === 1 ? -1 : 1));
  const total = here + elsewhere;
  if (total <= most) return "";
  const contracts = elsewhere > 0 ? `${total} contracts in all symbols` : `That would be ${total} contracts`;
  return `${contracts}, the limit is ${most}.`;
}

function contractsOf(groups: readonly Group[], symbol: string, side: Side): number {
  const own = groups.filter((group) => group.symbol === symbol && group.side === side);
  return own.reduce((sum, group) => sum + group.open + orderedIn(group), 0);
}

/** Two trades against each other add up to no position at all. One more entry would only hide them. */
export function opposedObjection({ side, intent }: Omit<Plan, "price">, groups: readonly Group[]): string {
  const isNew = intent === "open" || intent === "add";
  const isOpposed = isNew && groups.some((group) => group.open > 0 && group.side !== side);
  return isOpposed ? "Two opposite trades are open. Close them first." : "";
}

/** One entry turns a position around. The server keeps it where the last stop of the position is. */
export function reversalObjection({ side, intent }: Omit<Plan, "price">, groups: readonly Group[]): string {
  if (intent !== "reverse") return "";
  if (groups.some((group) => group.open > 0 && isInDoubt(group))) return IN_DOUBT;
  const lastStop = Math.max(...aimsOf(groups, "stop").map((aim) => aim * side)) * side;
  const isReversal = (leg: Leg): boolean => leg.role === "entry" && leg.side === side && (leg.asked ?? leg.price) === lastStop;
  return groups.some(({ legs }) => legs.some(isReversal)) ? "A reversal is already waiting." : "";
}

/**
 * A limit against the position becomes the target of the trades that have none. The broker links target and stop only when
 * they come together, so a trade needs its stop first.
 */
export function targetObjection({ side, price }: Plan, groups: readonly Group[], quote: number | null): string {
  const open = groups.filter((group) => group.open > 0 && group.side !== side);
  const bare = open.filter((group) => aimsOf([group], "target").length === 0);
  if (open.some(isInDoubt)) return IN_DOUBT;
  if (bare.length === 0) return "To take profit there, move the target.";
  if (bare.some((group) => orderedIn(group) > 0)) return "Its entry still waits for the rest.";
  if (bare.some((group) => aimsOf([group], "stop").length === 0)) return "There is no stop. Use Protect now first.";
  return quote !== null && excessOf("LMT", side, price, quote) >= 0 ? "To get out now, use Close." : "";
}

/** A limit beyond the market is filled at once. That is fine for some ticks and a mistake for more. */
export function limitObjection({ side, price }: Plan, quote: number | null, most: number, textOf: TextOf): string {
  const excess = quote === null ? 0 : excessOf("LMT", side, price, quote);
  return excess > most ? `The limit lies ${textOf(excess)} beyond the market.` : "";
}

/** A stop entry that the market has passed gets in late. With less than half of the way to its target left it risks more than it can win. */
export function wayObjection({ side, price }: Plan, last: number | null, target: number | null, textOf: TextOf): string {
  const isLate = last !== null && target !== null && 2 * excessOf("STP", side, price, last) > (target - price) * side;
  return isLate ? `Half of the way to the target ${textOf(target)} is gone.` : "";
}

/** What the position has on the way to the price takes effect before the order would. */
export function exitsObjection(plan: Plan, groups: readonly Group[], textOf: TextOf): string {
  const { side, intent, price } = plan;
  const direction = intent === "add" ? side : -side;
  /** How far the exits lie beyond the price, in the direction in which the position earns. */
  const leadsOf = (role: ExitRole): readonly number[] => aimsOf(groups, role).map((aim) => (aim - price) * direction);
  const at = (lead: number): string => textOf(price + lead * direction);
  const stops = leadsOf("stop");
  if (intent === "exit") {
    const last = Math.min(...stops);
    const open = groups.filter((group) => group.open > 0);
    const canGetOne = open.some((group) => !isInDoubt(group) && aimsOf([group], "stop").length === 0);
    if (canGetOne || last < 0) return "";
    if (open.some(isInDoubt)) return IN_DOUBT;
    return stops.length === 0 ? "" : `The stop is already at ${at(last)}.`;
  }
  const first = Math.max(...stops);
  if (first > 0 || (first === 0 && intent === "add")) return `The stop at ${at(first)} comes first.`;
  const target = Math.min(...leadsOf("target"));
  return target <= 0 ? `The target at ${at(target)} comes first.` : "";
}

function orderedIn({ legs }: Group): number {
  return legs.filter(({ role }) => role === "entry").reduce((sum, { quantity, filled }) => sum + quantity - filled, 0);
}
