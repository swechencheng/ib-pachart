/** From orders to lines: orders that do the same at the same price are one line on the chart and in the panel. */

import type { Group, Leg, OrderType, Position, Role, Side } from "../protocol.ts";

export interface OrderLine {
  /** Stays the same while the line moves, so that nothing is built anew under the finger. */
  readonly key: string;
  readonly orderIds: readonly number[];
  readonly groupIds: readonly string[];
  readonly role: Role;
  readonly side: Side;
  readonly type: OrderType;
  /** What is still to be filled. */
  readonly quantity: number;
  /** Confirmed by the broker; null for a market order. */
  readonly price: number | null;
  /** The wished price while the broker has not confirmed it. */
  readonly asked: number | null;
  readonly status: Leg["status"];
  /** An exit of a trade of which nothing is open: it waits for its entry, also while it is being changed. */
  readonly isWaiting: boolean;
  readonly note: string;
  /** Average entry of the groups behind an exit: open trades use their own price, waiting ones the entry order's. */
  readonly entry: number | null;
}

/** These can last for hours, and in them less can be done with an order: it must not hold up the others at its price. */
const LASTING: readonly Leg["status"][] = ["held", "pending", "cancelling", "unknown"];

/** The living orders of one contract as lines, in the order of the groups. */
export function orderLines(groups: readonly Group[], contractId: number): readonly OrderLine[] {
  const lines = new Map<string, OrderLine>();
  for (const group of groups) {
    if (group.contractId !== contractId) continue;
    const entry = group.legs.find((leg) => leg.role === "entry");
    for (const leg of group.legs) {
      const isWaiting = leg !== entry && entry !== undefined && group.open === 0;
      const state = LASTING.includes(leg.status) ? leg.status : "";
      const id = [leg.role, leg.side, leg.type, leg.price, leg.asked, state, isWaiting].join(":");
      const known = lines.get(id);
      lines.set(id, known === undefined ? firstOf(group, leg, { entry: entry?.price ?? null, isWaiting }) : joined(known, group, leg));
    }
  }
  return [...lines.values()];
}

function firstOf(group: Group, leg: Leg, { entry, isWaiting }: Pick<OrderLine, "entry" | "isWaiting">): OrderLine {
  return {
    key: `${leg.role}-${leg.orderId}`,
    orderIds: [leg.orderId],
    groupIds: [group.id],
    role: leg.role,
    side: leg.side,
    type: leg.type,
    quantity: leg.quantity - leg.filled,
    price: leg.price,
    asked: leg.asked,
    status: leg.status,
    isWaiting,
    note: leg.note,
    entry: leg.role === "entry" ? null : entry,
  };
}

function joined(line: OrderLine, group: Group, leg: Leg): OrderLine {
  return {
    ...line,
    orderIds: [...line.orderIds, leg.orderId],
    groupIds: line.groupIds.includes(group.id) ? line.groupIds : [...line.groupIds, group.id],
    quantity: line.quantity + leg.quantity - leg.filled,
    status: line.status === leg.status ? line.status : "changing",
    note: line.note || leg.note,
  };
}

/** Dollars a position would make at `price`, before commission. */
export function resultAt(position: Pick<Position, "quantity" | "average">, price: number, tickValue: number): number {
  return (price - position.average) * position.quantity * tickValue;
}

/** "Buy limit", "Sell stop", "Stop", "Target": how a line is called. */
export function lineName(line: Pick<OrderLine, "role" | "side" | "type">): string {
  if (line.role === "stop") return "Stop";
  if (line.role === "target") return "Target";
  const side = line.side === 1 ? "Buy" : "Sell";
  if (line.role === "exit") return `${side} to close`;
  return `${side} ${{ STP: "stop", LMT: "limit", MKT: "market" }[line.type]}`;
}
