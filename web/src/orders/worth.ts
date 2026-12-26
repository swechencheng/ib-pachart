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

/** What waits behind one entry order: the contracts still to be filled and the prices of their exits. */
export interface Bracket {
  readonly quantity: number;
  readonly stop: number | null;
  readonly target: number | null;
}

/** One bracket for each entry order of a line; none for a line of exits. */
export function bracketsOf(line: OrderLine, groups: readonly Group[]): readonly Bracket[] {
  return groups.flatMap((group) =>
    group.legs
      .filter((leg) => leg.role === "entry" && line.orderIds.includes(leg.orderId))
      .map((leg) => ({
        quantity: leg.quantity - leg.filled,
        stop: exitPrice(group, "stop"),
        target: exitPrice(group, "target"),
      })),
  );
}

/** The wish counts, because the broker is about to have it. */
function exitPrice(group: Group, role: Role): number | null {
  const exit = group.legs.find((leg) => leg.role === role);
  return exit?.asked ?? exit?.price ?? null;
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

function exitText(line: OrderLine, price: number, { position, tickValue }: WorthFacts): string {
  const average = position?.average ?? null;
  // A waiting exit belongs to an entry that is not part of the position yet.
  const base = line.status === "held" ? (line.entry ?? average) : (average ?? line.entry);
  if (base === null) return "";
  return resultText(resultAt({ quantity: -line.side * line.quantity, average: base }, price, tickValue));
}
