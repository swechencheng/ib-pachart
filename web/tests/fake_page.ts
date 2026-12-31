/** A page with one symbol and a server that only writes down what it is told. For tests in happy-dom. */

import { type ServerApi, connectServer } from "../src/net/api.ts";
import {
  type Ack,
  type Command,
  type Position,
  PROTOCOL_VERSION,
  type Signal,
  type SignalBar,
  type Trade,
} from "../src/protocol.ts";
import { chosenQuantity, chosenRule, isReversing } from "../src/settings.ts";
import * as state from "../src/state.ts";

export const MES = {
  symbol: "MES",
  name: "Micro E-mini S&P 500",
  tickSize: 0.25,
  decimals: 2,
  tickValue: 1.25,
  family: "ES",
} as const;
export const NQ = { ...MES, symbol: "NQ", name: "E-mini Nasdaq-100", tickValue: 5, family: "NQ" } as const;

export const CONTRACT = { id: 11, name: "MESH7", month: "202703" } as const;
/** The chart of another index. */
export const NASDAQ: state.Market = { symbol: "NQ", instrument: NQ, contract: { ...CONTRACT, id: 22, name: "NQH7" }, roll: null };

/** Entry one tick beyond the bar 6908.00 to 6911.75, stops at its other end. */
export const SIGNAL_BAR: SignalBar = { time: 3000, buy: [27648, 27631, 27682], sell: [27631, 27648, 27597] };
/** Both bars are alike; half of one is 8 ticks. */
export const PAD: Signal = { now: SIGNAL_BAR, close: { ...SIGNAL_BAR, time: 3300 }, nearest: 8 };

/** What the server starts with in MES. */
export const RULE = { mode: "swing", ticks: 20, r: 2 } as const;

export const EMPTY_TRADE: Trade = {
  t: "trade",
  account: "paper",
  link: "ready",
  reason: "",
  other: null,
  positions: [],
  groups: [],
  armed: [],
  fills: [],
  day: { date: "2027-01-05", realized: 0, commission: 0, trades: 0, losers: 0, blocked: "", isLifted: false },
  flatten: null,
  alerts: [],
  limits: {
    maxContracts: 5,
    canOverride: true,
    quantity: 1,
    symbols: {
      MES: { maxChaseTicks: 4, rule: RULE },
      NQ: { maxChaseTicks: 16, rule: { ...RULE, ticks: 80 } },
    },
  },
};

export const positionOf = (quantity: number, average = 27633): Position => ({
  symbol: "MES",
  contractId: CONTRACT.id,
  contract: CONTRACT.name,
  quantity,
  average,
  atBroker: null,
});

export interface FakeServer {
  readonly commands: Command[];
  readonly calls: string[];
  /** The next answers; without one every command is accepted. */
  answer: Partial<Ack> | null;
  /** What its clock shows, in seconds. */
  now: number;
}

/** Put the page into the state of a trader who is connected, flat and looks at MES. */
export function openPage(): FakeServer {
  const server: FakeServer = { commands: [], calls: [], answer: null, now: 1_799_200_000 };
  const ack = (): Promise<Ack> => Promise.resolve({ t: "ack", id: "1", ok: true, code: "", text: "", ...server.answer });
  const api: ServerApi = {
    watch: (symbol) => void server.calls.push(`watch ${symbol}`),
    command: (command) => (server.commands.push(command), ack()),
    switchAccount: (to, isConfirmed) => (server.calls.push(`account ${to} ${isConfirmed}`), ack()),
    rollNow: (symbol) => (server.calls.push(`roll ${symbol}`), ack()),
    nowMs: () => server.now * 1000,
  };
  connectServer(api);
  state.connection.value = "live";
  state.hello.value = {
    t: "hello",
    version: PROTOCOL_VERSION,
    build: "test",
    nowMs: 0,
    canTrade: true,
    address: "127.0.0.1",
    isSimulated: true,
    instruments: [MES, NQ],
    defaultSymbol: "MES",
  };
  state.market.value = { symbol: "MES", instrument: MES, contract: CONTRACT, roll: null };
  state.trade.value = EMPTY_TRADE;
  state.pad.value = PAD;
  state.lastPrice.value = 27640;
  state.bid.value = 27640;
  state.ask.value = 27641;
  state.toasts.value = [];
  state.question.value = null;
  state.layout.value = "wide";
  state.isPanelOpen.value = false;
  chosenQuantity.value = {};
  chosenRule.value = null;
  isReversing.value = false;
  return server;
}

/** Answer the open dialog; fails the test when there is none. */
export function answerQuestion(isYes: boolean): string {
  const asked = state.question.value;
  if (asked === null) throw new Error("no question is open");
  asked.answer(isYes);
  return asked.title;
}
