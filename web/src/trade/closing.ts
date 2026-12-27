/** What has to wait while the desk closes a position or a part of it. It refuses the same, but only after the press. */

import type { Group } from "../protocol.ts";
import type { Intent } from "./intent.ts";
import type { OrderLine } from "./lines.ts";

const ALL = "The position is being closed.";
const PART = "A part of the position is being closed.";

/** Nothing is added to trades of which something is being closed, and their orders belong to the desk. */
export function closingObjection(groups: readonly Group[]): string {
  if (!groups.some(({ isClosing, isShrinking }) => isClosing || isShrinking)) return "";
  return stayingOf(groups).some(({ open }) => open > 0) ? PART : ALL;
}

/** What stays open for now can still be closed, protected and turned round. */
export function restObjection(groups: readonly Group[]): string {
  const objection = closingObjection(groups);
  return objection === PART ? "" : objection;
}

/** What keeps an entry away, by what it is meant for. */
export function closingObjectionTo(intent: Intent, groups: readonly Group[]): string {
  return intent === "exit" || intent === "reverse" ? restObjection(groups) : closingObjection(groups);
}

/** Without the trades that go as a whole: their exits take effect before no other order any more. */
export function stayingOf(groups: readonly Group[]): readonly Group[] {
  return groups.filter(({ isClosing }) => !isClosing);
}

/** The trades to which the orders of a line belong. */
export function tradesOf({ groupIds }: Pick<OrderLine, "groupIds">, groups: readonly Group[]): readonly Group[] {
  return groups.filter(({ id }) => groupIds.includes(id));
}
