/** The orders of the shown contract as rows, the one in the trader's hand included. */

import { priceText } from "../format.ts";
import type { InstrumentInfo } from "../protocol.ts";
import { lineName, type OrderLine } from "../trade/lines.ts";
import { cancelObstacle, CLOSING } from "./objection.ts";
import { type Grip, type Row, type Stroke, WAITING } from "./rows.ts";
import { amountAt, type WorthFacts } from "./worth.ts";

/** A line that is being dragged. */
export interface Held {
  /** The key its row had when it was grabbed; it keeps it, so that the chip under the finger stays the same. */
  readonly key: string;
  /** The orders that were grabbed. The server may join them with others or split them meanwhile. */
  readonly orderIds: readonly number[];
  readonly price: number;
}

export interface OrderRowFacts extends WorthFacts {
  readonly grid: Pick<InstrumentInfo, "tickSize" | "decimals">;
  /** Dropped prices the server does not show yet, by order id. */
  readonly wishes: ReadonlyMap<number, number>;
  readonly held: Held | null;
  /** Why the held line may not be dropped where it is, empty when it may. */
  readonly objection: string;
  /** Why no order can be changed at all, empty when they can. */
  readonly obstacle: string;
  /** Whether a command for this line is on its way. */
  readonly isBusy: (line: OrderLine) => boolean;
  readonly cancel: (line: OrderLine) => void;
  readonly gripOf: (line: OrderLine) => Grip;
}

/** What the chip says instead of an amount while the outcome is open. */
const OPEN_STATES: Readonly<Partial<Record<OrderLine["status"], string>>> = {
  sending: "sending",
  pending: "not at the exchange yet",
  cancelling: "cancelling",
  unknown: "outcome unknown",
};

export function orderRows(lines: readonly OrderLine[], facts: OrderRowFacts): readonly Row[] {
  const parts = partsInHand(lines, facts.held);
  return lines.flatMap((line) => {
    if (parts.includes(line)) return line === parts[0] ? (handRow(parts, facts) ?? []) : [];
    const row = rowOf(line, facts);
    if (row === null) return [];
    // The key stays with what is in the hand, also when the order that gave its name to it has fallen out.
    const isTaken = parts.length > 0 && row.key === facts.held?.key;
    return isTaken ? { ...row, key: `${row.key}-out` } : row;
  });
}

const isUnsettled = ({ status }: OrderLine): boolean => OPEN_STATES[status] !== undefined;

/** Whether the trader may give the line another price. */
export function isMovable(line: OrderLine): boolean {
  return line.role !== "exit" && !isUnsettled(line) && (line.price ?? line.asked) !== null;
}

/** The living orders of the line that was grabbed, as one line; null when there is nothing left to move. */
export function inHand(lines: readonly OrderLine[], held: Held | null): OrderLine | null {
  const parts = partsInHand(lines, held);
  const [first] = parts;
  if (first === undefined || held === null) return null;
  return {
    ...first,
    key: held.key,
    orderIds: parts.flatMap((part) => part.orderIds),
    groupIds: [...new Set(parts.flatMap((part) => part.groupIds))],
    quantity: parts.reduce((sum, part) => sum + part.quantity, 0),
    price: strictest(parts),
  };
}

/** Only a move of stops asks for it: of those the one that protects best, a move away from it takes protection away. */
function strictest(parts: readonly OrderLine[]): number | null {
  const prices = parts.flatMap(({ price }) => price ?? []);
  if (prices.length === 0) return null;
  return parts[0]?.side === 1 ? Math.min(...prices) : Math.max(...prices);
}

function partsInHand(lines: readonly OrderLine[], held: Held | null): readonly OrderLine[] {
  if (held === null) return [];
  return lines.filter((line) => isMovable(line) && line.orderIds.some((id) => held.orderIds.includes(id)));
}

function rowOf(line: OrderLine, facts: OrderRowFacts): Row | null {
  const wished = wishOf(line, facts.wishes);
  const price = wished ?? line.price;
  if (price === null) return null;
  const isPending = wished !== null || isUnsettled(line);
  return {
    ...frameOf(line, price, facts),
    strokes: [...confirmedStroke(line), ...(wished === null ? [] : [ghostStroke(line, wished)])],
    isPriceShown: wished !== null && isMovable(line),
    state: line.status === "unknown" ? "unknown" : isPending ? "pending" : "calm",
    hint: line.note || (line.isWaiting ? "Waits for the entry." : ""),
  };
}

function handRow(parts: readonly OrderLine[], facts: OrderRowFacts): Row | null {
  const { held, objection } = facts;
  const line = inHand(parts, held);
  if (line === null || held === null) return null;
  return {
    ...frameOf(line, held.price, facts),
    strokes: [...parts.flatMap(confirmedStroke), ghostStroke(line, held.price)],
    isPriceShown: true,
    state: objection === "" ? "hand" : "wrong",
    hint: objection,
  };
}

function frameOf(line: OrderLine, price: number, facts: OrderRowFacts): Omit<Row, "strokes" | "isPriceShown" | "state" | "hint"> {
  const name = `${lineName(line)} ${line.quantity}`;
  const isClosing = facts.groups.some((group) => group.isClosing && line.groupIds.includes(group.id));
  const obstacle = facts.obstacle || (isClosing ? CLOSING : "");
  // The target goes through the market then, to be filled there: what it would bring at its price says nothing.
  const isWayOut = isClosing && line.role === "target";
  return {
    key: line.key,
    kind: "order",
    tone: line.role,
    price,
    // Stops to buy and limits to sell wait above the market.
    side: (line.side === 1) === (line.type === "STP") ? -1 : 1,
    name,
    priceText: priceText(price, facts.grid),
    amount: OPEN_STATES[line.status] ?? (isWayOut ? "closing" : amountAt(line, price, facts)),
    keys: [
      {
        text: "×",
        title: `Cancel ${name}`,
        look: "close",
        obstacle: obstacle || cancelObstacle(line) || (facts.isBusy(line) ? WAITING : ""),
        press: () => facts.cancel(line),
      },
    ],
    grip: obstacle === "" && isMovable(line) ? facts.gripOf(line) : null,
  };
}

/** The price the broker has yet to confirm: what the trader dropped a moment ago, else what the server passed on. */
function wishOf(line: OrderLine, wishes: ReadonlyMap<number, number>): number | null {
  const wished = wishes.get(line.orderIds[0] ?? 0) ?? line.asked;
  return wished === line.price ? null : wished;
}

function confirmedStroke(line: OrderLine): readonly Stroke[] {
  if (line.price === null) return [];
  const isOpen = isUnsettled(line);
  const isIdle = line.isWaiting || line.status === "held";
  return [{ price: line.price, dash: isOpen ? "dotted" : isIdle ? "dashed" : "solid", isThin: isOpen || isIdle, label: "full" }];
}

function ghostStroke(line: OrderLine, price: number): Stroke {
  return { price, dash: line.status === "sending" ? "dotted" : "dashed", isThin: true, label: "hollow" };
}
