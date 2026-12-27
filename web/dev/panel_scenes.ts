/** Everything the desk can be in, for looking at the panel. Prices are relative to the last one at that moment. */

import { batch } from "@preact/signals";
import { live } from "../src/data/live.ts";
import { server } from "../src/net/api.ts";
import type { Alert, Fill, Group, Leg, MarketStatus, Position, SetupRow, Side, SignalBar, Trade } from "../src/protocol.ts";
import { isPriceTicketOpen, isReversing } from "../src/settings.ts";
import * as state from "../src/state.ts";
import { groupOf, legOf } from "./orders_desk.ts";
import { EMPTY_TRADE, MES } from "./world.ts";

const ELSEWHERE = { symbol: "MNQ", contractId: 41, contract: "MNQH7" } as const;
const OLD_CONTRACT = { contractId: 10, contract: "MESZ6" } as const;
const OTHERS = "the account holds 3 MESH7, this desk 1: the rest was traded by hand or by another program";

const now = (): number => state.lastPrice.value ?? 0;
const runningBar = (): number => live.store.bars.at(-1)?.time ?? 0;
const set = (change: Partial<Trade>): void => void (state.trade.value = { ...EMPTY_TRADE, fills: fills(), ...change });
/** What goes together with every other scene: `long 1,link down`. */
const change = (values: Partial<Trade>): void => void (state.trade.value = { ...(state.trade.value ?? EMPTY_TRADE), ...values });
const alert = (kind: Alert["kind"], subject: string, level: Alert["level"], text: string, orderIds: readonly number[] = []): Alert => ({
  kind,
  subject,
  level,
  text,
  orderIds,
});

/** The contract on the chart. */
const shown = (): Pick<Position, "symbol" | "contractId" | "contract"> => {
  const { symbol, contract } = state.market.value ?? { symbol: "MES", contract: { id: 11, name: "MESH7" } };
  return { symbol, contractId: contract.id, contract: contract.name };
};

const position = (quantity: number, average: number, values: Partial<Position> = {}): Position => ({
  ...shown(),
  quantity,
  average,
  atBroker: null,
  ...values,
});

/** An open trade with its exits, `stop` and `target` ticks away from the price. */
function open(id: string, firstId: number, side: Side, quantity: number, exits: { stop: number; target: number }): Group {
  const away: Side = side === 1 ? -1 : 1;
  return groupOf(
    id,
    side,
    [
      legOf(firstId, "stop", away, now() - side * exits.stop, { quantity }),
      legOf(firstId + 1, "target", away, now() + side * exits.target, { quantity }),
    ],
    { quantity, open: quantity },
  );
}

function waiting(id: string, firstId: number, side: Side, distance: number, values: Partial<Leg> = {}): Group {
  const entry = now() + side * distance;
  const away: Side = side === 1 ? -1 : 1;
  return groupOf(id, side, [
    legOf(firstId, "entry", side, entry, values),
    legOf(firstId + 1, "target", away, entry + side * 34, { status: "held" }),
    legOf(firstId + 2, "stop", away, entry - side * 17, { status: "held" }),
  ]);
}

function fills(): readonly Fill[] {
  const time = Math.floor(server().nowMs() / 1000);
  const at = (minutes: number, side: Side, quantity: number, price: number, role: Fill["role"]): Fill => ({
    id: `${minutes}`,
    symbol: shown().symbol,
    contractId: shown().contractId,
    time: time - minutes * 60,
    side,
    quantity,
    price: now() + price,
    role,
  });
  return [
    at(212, 1, 1, 14, "entry"),
    at(196, -1, 1, 48, "target"),
    at(141, -1, 2, 6, "entry"),
    at(133, 1, 2, 19, "stop"),
    at(64, 1, 1, -21, "entry"),
    at(22, -1, 1, 9, "exit"),
  ];
}

const setMarket = (change: Partial<MarketStatus>): void => {
  const until = Math.ceil(server().nowMs() / 3_600_000) * 3600;
  if (state.status.value !== null) state.status.value = { ...state.status.value, markets: { MES: { isOpen: true, isStale: false, until, ...change } } };
};

/** The same bars at the prices of the Nasdaq future, which are as long as prices get here. */
function showNasdaq(): void {
  const shift = 100_000 - now();
  const bars = live.store.bars.map((bar) => ({
    ...bar,
    open: bar.open + shift,
    high: bar.high + shift,
    low: bar.low + shift,
    close: bar.close + shift,
  }));
  const instrument = { ...MES, symbol: "NQ", name: "E-mini Nasdaq-100", tickValue: 5, family: "NQ" };
  const contract = { id: 21, name: "NQH7", month: "202703", lastTradeDate: "2027-03-19" };
  const shifted = (bar: SignalBar | null | undefined): SignalBar | null => {
    const row = ([entry, stop, target]: SetupRow): SetupRow => [entry + shift, stop + shift, target === null ? null : target + shift];
    return bar === null || bar === undefined ? null : { ...bar, buy: row(bar.buy), sell: row(bar.sell) };
  };
  const { pad } = state;
  batch(() => {
    live.store.reset(bars, false);
    pad.value = { now: shifted(pad.value?.now), close: shifted(pad.value?.close) };
    [state.lastPrice.value, state.bid.value, state.ask.value] = [100_000, 100_000, 100_001];
    if (state.status.value !== null) state.status.value = { ...state.status.value, markets: { NQ: { isOpen: true, isStale: false, until: 0 } } };
    state.market.value = { symbol: "NQ", instrument, contract, roll: null };
  });
}

const armed = (side: Side, quantity = 1): Trade["armed"][number] => ({
  id: `armed${side}`,
  symbol: state.market.value?.symbol ?? "MES",
  side,
  quantity,
  bar: runningBar(),
  rule: EMPTY_TRADE.limits.rule,
  reverse: false,
});

export const SCENES: Readonly<Record<string, () => void>> = {
  flat: () => set({}),
  "left behind": () => {
    const beyond = (state.pad.value?.now?.buy[0] ?? now()) + 19;
    batch(() => {
      set({});
      [state.lastPrice.value, state.bid.value, state.ask.value] = [beyond, beyond, beyond + 1];
    });
  },
  armed: () => set({ armed: [armed(1)] }),
  "armed 3": () => set({ armed: [armed(1, 3), armed(-1, 3)] }),
  waiting: () => set({ groups: [waiting("w", 21, 1, 9)] }),
  sending: () => set({ groups: [waiting("w", 21, 1, 9, { status: "sending" })] }),
  pending: () => set({ groups: [waiting("w", 21, 1, 9, { status: "pending" }), waiting("v", 31, -1, 9, { status: "pending", quantity: 5 })] }),
  pair: () => set({ groups: [waiting("p1", 31, 1, 11), waiting("p2", 41, -1, 11)] }),
  "long 1": () => set({ positions: [position(1, now() - 12)], groups: [open("l", 11, 1, 1, { stop: 19, target: 38 })] }),
  "short 3": () =>
    set({
      positions: [position(-3, now() + 6.333)],
      groups: [open("s1", 11, -1, 2, { stop: 16, target: 30 }), open("s2", 13, -1, 1, { stop: 21, target: 30 })],
    }),
  "long and waiting": () =>
    set({
      positions: [position(2, now() - 12)],
      groups: [open("l", 11, 1, 2, { stop: 19, target: 38 }), waiting("w", 21, 1, 14)],
    }),
  elsewhere: () =>
    set({
      positions: [position(1, now() - 12), position(-1, 100_000, ELSEWHERE)],
      groups: [open("l", 11, 1, 1, { stop: 19, target: 38 })],
    }),
  moving: () => {
    const group = open("l", 11, 1, 2, { stop: 19, target: 38 });
    const legs = group.legs.map((leg): Leg => (leg.role === "stop" ? { ...leg, asked: now() - 9, status: "changing" } : leg));
    set({ positions: [position(2, now() - 5)], groups: [{ ...group, trail: "bar", legs }] });
  },
  closing: () => {
    const group = open("l", 11, 1, 2, { stop: 19, target: 38 });
    set({ positions: [position(2, now() - 5)], groups: [{ ...group, isClosing: true }] });
  },
  unprotected: () =>
    set({
      positions: [position(1, now() - 3)],
      groups: [groupOf("u", 1, [], { quantity: 1, open: 1 })],
      alerts: [alert("unprotected", "u", "bad", "1 MESH7 is open without a stop")],
    }),
  unknown: () => {
    const group = open("x", 11, 1, 1, { stop: 19, target: 38 });
    const legs = group.legs.map((leg): Leg => ({ ...leg, status: "unknown", note: "The broker does not list this order any more." }));
    set({
      positions: [position(1, now() - 3)],
      groups: [{ ...group, legs }],
      alerts: [alert("unknown", "x", "bad", "the broker does not know MES stop 6431.00 any more; the account holds 1 MESH7")],
    });
  },
  strangers: () => {
    const which = "MES entry 6442.25, target 6450.75 and stop 6438.00";
    const going = "MES stop 6431.00, which the ledger does not know, is being cancelled; the account holds 0 MESH7";
    set({
      alerts: [
        alert("stranger", "s", "bad", `${which} are alive at the broker, but the ledger does not know them; the account holds 0 MESH7`, [71]),
        alert("stranger", "t", "warn", going),
      ],
    });
  },
  overdue: () =>
    set({
      positions: [position(1, now() + 24)],
      groups: [{ ...open("o", 11, 1, 1, { stop: -4, target: 60 }), isClosing: true }],
      alerts: [alert("overdue", "o", "bad", "the market went beyond MES stop 6436.75 and it was not filled: the desk is closing the trade")],
    }),
  blocked: () => change({ day: { ...EMPTY_TRADE.day, realized: -512.44, losers: 3, blocked: "3 losing trades today, no more entries" } }),
  "blocked real": () => {
    const blocked = "the loss of today is $302.18, the limit $300.00, no more entries";
    change({ account: "real", limits: { ...EMPTY_TRADE.limits, canOverride: false }, day: { ...EMPTY_TRADE.day, realized: -302.18, blocked } });
  },
  flatten: () =>
    set({
      positions: [position(1, now() - 12)],
      groups: [open("l", 11, 1, 1, { stop: 19, target: 38 })],
      flatten: { at: Math.floor(server().nowMs() / 1000) + 600, isKept: false },
      alerts: [alert("flatten", "MES", "warn", "MES is closed at 22:55, before the break at 23:00")],
    }),
  "kept open": () =>
    set({
      positions: [position(1, now() - 12)],
      groups: [open("l", 11, 1, 1, { stop: 19, target: 38 })],
      flatten: { at: Math.floor(server().nowMs() / 1000) + 600, isKept: true },
    }),
  mismatch: () =>
    set({
      positions: [position(1, now() - 12, { atBroker: 3 })],
      groups: [open("l", 11, 1, 1, { stop: 19, target: 38 })],
      alerts: [alert("mismatch", "MES", "warn", OTHERS)],
    }),
  rolled: () => {
    set({
      positions: [position(2, now() - 40, OLD_CONTRACT)],
      groups: [{ ...open("old", 51, 1, 2, { stop: 60, target: 90 }), contractId: OLD_CONTRACT.contractId }],
      alerts: [alert("roll", "MES", "warn", "MESZ6 is not traded here any more: close what is left of it")],
    });
  },
  retired: () => {
    const text = "a trade in ES is still open, but ES is not set up here any more: its orders go on working, close it here or set ES up again";
    set({ alerts: [alert("retired", "ES", "warn", text)] });
  },
  "three alerts": () =>
    set({
      positions: [position(1, now() - 3)],
      groups: [groupOf("u", 1, [], { quantity: 1, open: 1 })],
      day: { ...EMPTY_TRADE.day, blocked: "3 losing trades today, no more entries" },
      alerts: [
        alert("unprotected", "u", "bad", "1 MESH7 is open without a stop"),
        alert("mismatch", "MES", "warn", OTHERS),
        alert("roll", "MES", "warn", "MESH7 expires soon: the roll waits until your trades in it are closed"),
      ],
    }),
  "link down": () => change({ link: "down", reason: "no gateway on port 4002" }),
  "no trade data": () => void (state.trade.value = null),
  lost: () => void (state.connection.value = "lost"),
  live: () => void (state.connection.value = "live"),
  closed: () => setMarket({ isOpen: false }),
  stale: () => setMarket({ isStale: true }),
  "market open": () => setMarket({}),
  "no bar yet": () => void (state.pad.value = null),
  real: () => change({ account: "real" }),
  nasdaq: showNasdaq,
  reverse: () => void (isReversing.value = !isReversing.value),
  "price ticket": () => void (isPriceTicketOpen.value = !isPriceTicketOpen.value),
};
