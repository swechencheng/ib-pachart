/** How the panel lists the orders of a contract, and what it says about each one. */

import type { OrderLine } from "../trade/lines.ts";

const RANKS: Readonly<Record<OrderLine["role"], number>> = { entry: 0, stop: 1, target: 2, exit: 3 };

/** What waits to get in first, then the ways out. The place of an order depends on nothing that changes: rows never swap. */
export function listed(lines: readonly OrderLine[]): readonly OrderLine[] {
  return lines.toSorted((a, b) => RANKS[a.role] - RANKS[b.role]);
}

/** Empty for an order that plainly works. `isWished`: a new price was dropped or typed that the server does not show yet. */
export function stateWords({ status, asked }: OrderLine, isWished: boolean): string {
  switch (status) {
    case "sending":
    case "cancelling":
      return status;
    case "unknown":
      return "outcome unknown";
    case "changing":
      return "changing";
    case "held":
      return isWished || asked !== null ? "changing" : "waits for the entry";
    case "working":
      return isWished ? "changing" : "";
  }
}

/** Why this order cannot be cancelled, as a sentence; empty when it can. */
export function cancelObstacle({ role, status }: OrderLine): string {
  if (status === "cancelling") return "It is being cancelled already.";
  if (status === "unknown") return "It is not known what became of this order.";
  if (role === "exit") return "The order that closes the position cannot be cancelled.";
  return role === "stop" && status === "held" ? "An entry never waits without a stop. Cancel the entry." : "";
}
