/** What an order line means in dollars at a price, for its chip. */

import { moneyText, resultText } from "../format.ts";
import type { Group, Position, Role } from "../protocol.ts";
import { riskOf } from "../trade/intent.ts";
import { type OrderLine, resultAt } from "../trade/lines.ts";

export interface WorthFacts {
  readonly groups: readonly Group[];
  readonly position: Position | null;
  readonly tickValue: number;
}

/** One order of a line and the trade it belongs to, with the prices of the orders that still wait there. */
export interface Bracket {
  /** What is still to be filled of the order. */
  readonly quantity: number;
  /** Whether contracts of the trade are open. */
  readonly isOpen: boolean;
  readonly entry: number | null;
  readonly stop: number | null;
  /** Null as well when it goes along with its entry, and so does not limit it. */
  readonly target: number | null;
}

/** One bracket for each order of a line. */
export function bracketsOf(line: OrderLine, groups: readonly Group[]): readonly Bracket[] {
  return groups.flatMap((group) =>
    group.legs
      .filter((leg) => line.orderIds.includes(leg.orderId))
      .map((leg) => ({
        quantity: leg.quantity - leg.filled,
        isOpen: group.open > 0,
        entry: goalOf(group, "entry"),
        stop: goalOf(group, "stop"),
        target: isStretching(group, groups) ? null : goalOf(group, "target"),
      })),
  );
}

/**
 * Whether the group is one side of a breakout pair whose target lies one range behind its entry. When an entry of a pair is
 * moved, the server moves such targets and the stop of the other side along.
 */
function isStretching(group: Group, groups: readonly Group[]): boolean {
  const [entry, target] = [goalOf(group, "entry"), goalOf(group, "target")];
  if (entry === null || target === null || group.open > 0) return false;
  const others = groups.filter((other) => other.contractId === group.contractId && other.side !== group.side && other.open === 0);
  return others.some((other) => (entry - (goalOf(other, "entry") ?? entry)) * group.side === (target - entry) * group.side);
}

/** The wish counts, because the broker is about to have it. */
function goalOf(group: Group, role: Role): number | null {
  const leg = group.legs.find((item) => item.role === role);
  return leg?.asked ?? leg?.price ?? null;
}

/** "−$47.50" for an exit, "risk $23.75" for an entry; empty when it cannot be known. */
export function amountAt(line: OrderLine, price: number, facts: WorthFacts): string {
  return line.role === "entry" ? riskText(line, price, facts) : exitText(line, price, facts);
}

function riskText(line: OrderLine, price: number, { groups, tickValue }: WorthFacts): string {
  const brackets = bracketsOf(line, groups);
  if (brackets.length === 0 || brackets.some(({ stop }) => stop === null)) return "";
  const risk = brackets.reduce((sum, { stop, quantity }) => sum + riskOf(price, stop ?? price, quantity, tickValue), 0);
  return `risk ${moneyText(risk)}`;
}

function exitText(line: OrderLine, price: number, { groups, position, tickValue }: WorthFacts): string {
  let result = 0;
  for (const { quantity, isOpen, entry } of bracketsOf(line, groups)) {
    // An exit that waits belongs to an entry that is not part of the position yet.
    const average = isOpen ? (position?.average ?? null) : entry;
    if (average === null) return "";
    result += resultAt({ quantity: -line.side * quantity, average }, price, tickValue);
  }
  return resultText(result);
}
