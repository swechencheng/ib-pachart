/**
 * The desk of the playground: it answers the commands of the chart as the server would, a moment later, with orders
 * that are sent, asked for, confirmed, refused and filled. Good enough to look at, no model of the real one.
 */

import type { ServerApi } from "../src/net/api.ts";
import type { Ack, Command, Fill, Group, Leg, Position, Role, Side } from "../src/protocol.ts";
import { market, trade } from "../src/state.ts";
import { intentOf, isWayOut } from "../src/trade/intent.ts";

const ACCEPT_MS = 60;
const CONFIRM_MS = 450;
const RISK = 20;

type Entry = Extract<Command, { c: "at" | "pair" }>;

export interface Desk {
  readonly api: ServerApi;
  /** The answer to the next command is no. */
  refuseNext(): void;
  show(groups: readonly Group[], positions?: readonly Position[], fills?: readonly Fill[]): void;
  /** Lets the price touch orders. Call it with every price. */
  touch(price: number): void;
}

export const legOf = (orderId: number, role: Role, side: Side, price: number, values: Partial<Leg> = {}): Leg => ({
  orderId,
  role,
  side,
  type: role === "stop" || role === "entry" ? "STP" : "LMT",
  quantity: 1,
  filled: 0,
  price,
  asked: null,
  status: "working",
  note: "",
  ...values,
});

export const groupOf = (id: string, side: Side, legs: readonly Leg[], values: Partial<Group> = {}): Group => ({
  id,
  symbol: market.value?.symbol ?? "MES",
  contractId: market.value?.contract.id ?? 0,
  side,
  quantity: legs[0]?.quantity ?? 1,
  open: 0,
  created: 0,
  trail: "off",
  isClosing: false,
  isShrinking: false,
  legs,
  ...values,
});

export function createDesk(nowMs: () => number): Desk {
  let isRefusing = false;
  let lastId = 1000;

  const change = (update: (group: Group) => Group | null): void => {
    const known = trade.value;
    if (known !== null) trade.value = { ...known, groups: known.groups.flatMap((group) => update(group) ?? []) };
  };
  const changeLegs = (ids: readonly number[], update: (leg: Leg, group: Group) => Leg | null): void =>
    change((group) => {
      const isEntryGone = group.legs.some((leg) => leg.role === "entry" && ids.includes(leg.orderId) && update(leg, group) === null);
      const legs = group.legs.flatMap((leg) => (ids.includes(leg.orderId) ? (update(leg, group) ?? []) : leg));
      return isEntryGone ? null : { ...group, legs };
    });

  const newGroup = (side: Side, type: Leg["type"], price: number, quantity: number, exits: { stop: number; target: number }): Group => {
    const away: Side = side === 1 ? -1 : 1;
    lastId += 10;
    return groupOf(
      `g${lastId}`,
      side,
      [
        legOf(lastId, "entry", side, price, { type, quantity, status: "sending" }),
        legOf(lastId + 1, "target", away, exits.target, { quantity, status: "held" }),
        legOf(lastId + 2, "stop", away, exits.stop, { quantity, status: "held" }),
      ],
      { quantity },
    );
  };

  const enter = (command: Entry): void => {
    const { quantity } = command;
    const added =
      command.c === "at"
        ? [newGroup(command.side, command.type, command.price, quantity, { stop: command.price - RISK * command.side, target: command.price + 2 * RISK * command.side })]
        : [
            newGroup(1, "STP", command.upper, quantity, { stop: command.lower, target: 2 * command.upper - command.lower }),
            newGroup(-1, "STP", command.lower, quantity, { stop: command.upper, target: 2 * command.lower - command.upper }),
          ];
    if (trade.value !== null) trade.value = { ...trade.value, groups: [...trade.value.groups, ...added] };
    const ids = added.map(({ legs }) => legs[0]?.orderId ?? 0);
    setTimeout(() => changeLegs(ids, (leg) => ({ ...leg, status: "working" })), CONFIRM_MS);
  };

  const move = (orderIds: readonly number[], price: number): void => {
    // Exits that wait for their entry are no exception.
    changeLegs(orderIds, (leg) => ({ ...leg, asked: price, status: "changing" }));
    const confirm = (leg: Leg, group: Group): Leg => (leg.asked === price ? { ...leg, price, asked: null, status: restOf(leg, group) } : leg);
    setTimeout(() => changeLegs(orderIds, confirm), CONFIRM_MS);
  };

  /** An order against the position moves its stops; only when it reverses there is a new trade as well. */
  const enterAt = (command: Extract<Command, { c: "at" }>): void => {
    const { side, type, price, reverse, contractId } = command;
    const open = trade.value?.positions.find((position) => position.contractId === contractId)?.quantity ?? 0;
    const intent = intentOf(side, open, reverse, type === "LMT");
    if (intent === "exit" || intent === "reverse") {
      const stops = (trade.value?.groups ?? []).filter((group) => group.open > 0).flatMap(({ legs }) => legs.filter(({ role }) => role === "stop"));
      move(stops.map(({ orderId }) => orderId), price);
    }
    if (!isWayOut(intent)) enter(command);
  };

  const carryOut = (command: Command): void => {
    if (command.c === "move") {
      move(command.orderIds, command.price);
    } else if (command.c === "cancel") {
      changeLegs(command.orderIds, (leg) => ({ ...leg, status: "cancelling" }));
      setTimeout(() => changeLegs(command.orderIds, () => null), CONFIRM_MS);
    } else if (command.c === "at") {
      enterAt(command);
    } else if (command.c === "pair") {
      enter(command);
    }
  };

  const answer = async (command: Command): Promise<Ack> => {
    const isRefused = isRefusing;
    isRefusing = false;
    await new Promise((resolve) => setTimeout(resolve, ACCEPT_MS));
    if (!isRefused) carryOut(command);
    return { t: "ack", id: "", ok: !isRefused, code: isRefused ? "refused" : "", text: isRefused ? "The broker does not take this price." : "" };
  };

  const accepted = (): Promise<Ack> => Promise.resolve({ t: "ack", id: "", ok: true, code: "", text: "" });
  return {
    api: { watch: () => undefined, command: answer, switchAccount: accepted, rollNow: accepted, nowMs },
    refuseNext() {
      isRefusing = true;
    },
    show(groups, positions = [], fills = trade.value?.fills ?? []) {
      if (trade.value !== null) trade.value = { ...trade.value, groups, positions, fills };
    },
    touch(price) {
      for (const group of trade.value?.groups ?? []) touchGroup(group, price, nowMs());
    },
  };
}

/** How an order lives while nothing is asked of it. */
const restOf = ({ role }: Leg, { open }: Group): Leg["status"] => (open === 0 && role !== "entry" ? "held" : "working");

/** An entry that is reached opens the group, an exit that is reached closes it. */
function touchGroup(group: Group, price: number, nowMs: number): void {
  const known = trade.value;
  const reached = group.legs.find((leg) => leg.status === "working" && isReached(leg, price));
  if (known === null || reached === undefined) return;
  const isEntry = reached.role === "entry";
  const rest = group.legs.filter((leg) => leg !== reached).map((leg): Leg => ({ ...leg, status: "working" }));
  const fill: Fill = {
    id: `${reached.orderId}`,
    symbol: group.symbol,
    contractId: group.contractId,
    time: Math.floor(nowMs / 1000),
    side: reached.side,
    quantity: reached.quantity,
    price: reached.price ?? price,
    role: reached.role,
  };
  const groups = known.groups.flatMap((item) => (item !== group ? item : isEntry ? { ...group, open: group.quantity, legs: rest } : []));
  trade.value = { ...known, groups, fills: [...known.fills, fill], positions: positionsAfter(known.positions, fill) };
}

function isReached({ side, type, price }: Leg, last: number): boolean {
  if (price === null) return false;
  const isFromBelow = (side === 1) === (type === "STP");
  return isFromBelow ? last >= price : last <= price;
}

function positionsAfter(positions: readonly Position[], { symbol, contractId, side, quantity, price }: Fill): readonly Position[] {
  const open = positions.find((item) => item.contractId === contractId);
  const before = open?.quantity ?? 0;
  const after = before + side * quantity;
  const others = positions.filter((item) => item !== open);
  if (after === 0) return others;
  const isAdded = before * side >= 0;
  const average = isAdded ? ((open?.average ?? 0) * Math.abs(before) + price * quantity) / Math.abs(after) : (open?.average ?? price);
  return [...others, { symbol, contractId, contract: market.value?.contract.name ?? "", quantity: after, average, atBroker: null }];
}
