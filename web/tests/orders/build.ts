/** Orders for the tests of this folder. MES in ticks of 0.25: 27640 is 6910.00. */

import type { Row, Stroke } from "../../src/orders/rows.ts";
import type { Fill, Group, Leg, Role, Side, Trade } from "../../src/protocol.ts";
import { type OrderLine, orderLines } from "../../src/trade/lines.ts";
import { CONTRACT, EMPTY_TRADE, positionOf } from "../fake_page.ts";

const TYPES = { entry: "STP", stop: "STP", target: "LMT", exit: "LMT" } as const;

/** An order of a long trade, or of a short one with `side` turned around. */
export const leg = (orderId: number, role: Role, price: number | null, values: Partial<Leg> = {}): Leg => ({
  orderId,
  role,
  side: role === "entry" ? 1 : -1,
  type: TYPES[role],
  quantity: 1,
  filled: 0,
  price,
  asked: null,
  status: "working",
  note: "",
  ...values,
});

export const group = (id: string, legs: readonly Leg[], values: Partial<Group> = {}): Group => ({
  id,
  symbol: "MES",
  contractId: CONTRACT.id,
  side: 1,
  quantity: 1,
  open: 1,
  created: 0,
  origin: "signal",
  trail: "off",
  isClosing: false,
  legs,
  trouble: "",
  ...values,
});

/** A long entry at 27648 that waits, with its stop at 27631 and its target at 27682. */
export const waitingGroup = (id = "w", firstId = 1, quantity = 1): Group =>
  group(
    id,
    [
      leg(firstId, "entry", 27648, { quantity }),
      leg(firstId + 1, "target", 27682, { quantity, status: "held" }),
      leg(firstId + 2, "stop", 27631, { quantity, status: "held" }),
    ],
    { quantity, open: 0 },
  );

/** A short entry that waits while a long position is open: where the stop of the position is, it turns it around. */
export const reversal = (price: number): Group =>
  group("r", [leg(31, "entry", price, { side: -1 }), leg(32, "stop", price + 17, { side: 1, status: "held" })], { side: -1, open: 0 });

/** An open long with its stop at 27614 and its target at 27671; the entry was at 27633. */
export const openGroup = (id = "o", firstId = 11, quantity = 2): Group =>
  group(id, [leg(firstId, "target", 27671, { quantity }), leg(firstId + 1, "stop", 27614, { quantity })], {
    quantity,
    open: quantity,
  });

export const fill = (id: string, side: Side, price: number, values: Partial<Fill> = {}): Fill => ({
  id,
  symbol: "MES",
  contractId: CONTRACT.id,
  time: 3010,
  side,
  quantity: 1,
  price,
  role: "entry",
  ...values,
});

export const tradeOf = (groups: readonly Group[], values: Partial<Trade> = {}): Trade => ({ ...EMPTY_TRADE, groups, ...values });

/** The long trade above with its position. */
export const longTrade = (values: Partial<Trade> = {}): Trade =>
  tradeOf([openGroup()], { positions: [positionOf(2)], ...values });

/** The only line of these groups with this role. */
export function lineOf(groups: readonly Group[], role: Role): OrderLine {
  const [line, ...others] = orderLines(groups, CONTRACT.id).filter((item) => item.role === role);
  if (line === undefined || others.length > 0) throw new Error(`not exactly one line with the role ${role}`);
  return line;
}

export const stroke = (price: number, values: Partial<Stroke> = {}): Stroke => ({
  price,
  dash: "solid",
  isThin: false,
  label: "full",
  ...values,
});

/** The row of a stop at 27614 that nobody touches. */
export const row = (values: Partial<Row> = {}): Row => ({
  key: "stop-12",
  kind: "order",
  tone: "stop",
  price: 27614,
  side: 1,
  strokes: [stroke(values.price ?? 27614)],
  name: "Stop 2",
  priceText: "6903.50",
  isPriceShown: false,
  amount: "\u2212$47.50",
  state: "calm",
  hint: "",
  keys: [],
  grip: null,
  ...values,
});
