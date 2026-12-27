/**
 * A made-up market for the playground pages in this folder: look at one part of the page alone, without a server.
 * `npx vite --port <free port>` in web/, then open /dev/<part>.html. Not part of the build.
 */

import { batch } from "@preact/signals";
import { live } from "../src/data/live.ts";
import { SessionIndex } from "../src/data/sessions.ts";
import { BAR_SECONDS, type Bar } from "../src/data/types.ts";
import { connectServer, type ServerApi } from "../src/net/api.ts";
import {
  type Ack,
  type InstrumentInfo,
  PROTOCOL_VERSION,
  type SessionRow,
  type SetupRow,
  type Signal,
  type SymbolLimits,
  type Trade,
} from "../src/protocol.ts";
import * as state from "../src/state.ts";

const HOUR = 3600;
const DAY = 24 * HOUR;
/** Wednesday 2027-01-13 at 18:00 New York: the open of Thursday's session. */
const LAST_OPEN = Date.UTC(2027, 0, 13, 23) / 1000;
const SESSIONS_BACK = 30;

export const MES: InstrumentInfo = {
  symbol: "MES",
  name: "Micro E-mini S&P 500",
  tickSize: 0.25,
  decimals: 2,
  tickValue: 1.25,
  family: "ES",
};
const others = [
  { ...MES, symbol: "ES", name: "E-mini S&P 500", tickValue: 12.5 },
  { ...MES, symbol: "MNQ", name: "Micro E-mini Nasdaq-100", tickValue: 0.5, family: "NQ" },
  { ...MES, symbol: "NQ", name: "E-mini Nasdaq-100", tickValue: 5, family: "NQ" },
];

const ES_LIMITS: SymbolLimits = { maxChaseTicks: 4, rule: { mode: "swing", ticks: 20, r: 2 } };
const NQ_LIMITS: SymbolLimits = { maxChaseTicks: 16, rule: { mode: "swing", ticks: 80, r: 2 } };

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
  day: { date: "2027-01-14", realized: 42.1, commission: 3.66, trades: 3, losers: 1, blocked: "", isOverridden: false },
  flatten: null,
  alerts: [],
  limits: {
    maxContracts: 5,
    maxLosers: 3,
    maxLossUsd: 500,
    canOverride: true,
    quantity: 1,
    symbols: { MES: ES_LIMITS, ES: ES_LIMITS, MNQ: NQ_LIMITS, NQ: NQ_LIMITS },
  },
};

export interface WorldOptions {
  /** Where in Thursday's session the clock starts, in seconds after the open. */
  readonly start?: number;
  readonly ticksPerSecond?: number;
  readonly canTrade?: boolean;
}

/** Fills the state of the page and lets the price walk. Returns the function that stops it. */
export function startWorld({ start = 20.4 * HOUR, ticksPerSecond = 12, canTrade = true }: WorldOptions = {}): () => void {
  const startedAt = Date.now();
  const nowMs = (): number => (LAST_OPEN + start) * 1000 + (Date.now() - startedAt);
  const random = seeded(7);
  const sessions = sessionRows();
  const bars = history(sessions, nowMs() / 1000, random);
  connectServer(fakeServer(nowMs));
  batch(() => {
    state.connection.value = "live";
    state.hello.value = {
      t: "hello",
      version: PROTOCOL_VERSION,
      build: "dev",
      nowMs: nowMs(),
      canTrade,
      address: "127.0.0.1",
      isSimulated: true,
      instruments: [MES, ...others],
      defaultSymbol: "MES",
    };
    state.status.value = {
      t: "status",
      feed: "ready",
      reason: "",
      markets: { MES: { isOpen: true, until: LAST_OPEN + 23 * HOUR, isStale: false } },
    };
    const contract = { id: 11, name: "MESH7", month: "202703", lastTradeDate: "2027-03-19" };
    state.market.value = { symbol: "MES", instrument: MES, contract, roll: null };
    state.trade.value = canTrade ? EMPTY_TRADE : null;
    live.sessions.value = new SessionIndex(sessions);
    live.store.reset(bars, false);
    showPrices();
  });
  const timer = setInterval(() => {
    const last = live.store.bars.at(-1);
    if (last === undefined) return;
    const price = last.close + walk(random);
    const time = Math.floor(nowMs() / 1000 / BAR_SECONDS) * BAR_SECONDS;
    const isSame = time === last.time;
    const base = isSame ? last : { time, open: price, high: price, low: price, close: price };
    batch(() => {
      live.store.put([{ ...base, high: Math.max(base.high, price), low: Math.min(base.low, price), close: price }]);
      showPrices();
    });
  }, 1000 / ticksPerSecond);
  return () => clearInterval(timer);
}

/** What the server says about the newest bars. */
export function showPrices(): void {
  const last = live.store.bars.at(-1);
  if (last === undefined) return;
  state.lastPrice.value = last.close;
  state.bid.value = last.close;
  state.ask.value = last.close + 1;
  state.pad.value = signalOf(live.store.bars.slice(-21, -1), last);
}

function signalOf(final: readonly Bar[], running: Bar): Signal {
  const row = (entry: number, stop: number): SetupRow => [entry, stop, entry + 2 * (entry - stop)];
  const of = (bar: Bar): Signal["now"] => ({
    time: bar.time,
    buy: row(bar.high + 1, bar.low - 1),
    sell: row(bar.low - 1, bar.high + 1),
  });
  const last = final.at(-1);
  const halfBar = final.reduce((sum, { high, low }) => sum + high - low, 0) / (2 * Math.max(1, final.length));
  return { now: last === undefined ? null : of(last), close: of(running), nearest: Math.max(4, Math.ceil(halfBar)) };
}

function fakeServer(nowMs: () => number): ServerApi {
  const answer = (what: unknown): Promise<Ack> => {
    console.info("to the server:", JSON.stringify(what));
    return Promise.resolve({ t: "ack", id: "", ok: true, code: "", text: "" });
  };
  return {
    watch: (symbol) => void answer({ watch: symbol }),
    command: (command) => answer(command),
    switchAccount: (to, isConfirmed) => {
      if (state.trade.value !== null) state.trade.value = { ...state.trade.value, account: to };
      return answer({ to, isConfirmed });
    },
    rollNow: (symbol) => answer({ roll: symbol }),
    nowMs,
  };
}

/** Sessions of 23 hours on five days a week, some of them in the future. Regular hours 09:30 to 16:15 New York. */
function sessionRows(): readonly SessionRow[] {
  const rows: SessionRow[] = [];
  for (let back = Math.ceil((SESSIONS_BACK * 7) / 5); back >= -7; back -= 1) {
    const open = LAST_OPEN - back * DAY;
    const date = new Date((open + DAY) * 1000);
    if (date.getUTCDay() === 0 || date.getUTCDay() === 6) continue;
    rows.push([date.toISOString().slice(0, 10), open, open + 23 * HOUR, open + 15.5 * HOUR, open + 22.25 * HOUR]);
  }
  return rows;
}

function history(sessions: readonly SessionRow[], now: number, random: () => number): readonly Bar[] {
  const bars: Bar[] = [];
  let price = 27_600;
  let drift = 0;
  for (const [, open, close, rthOpen, rthClose] of sessions) {
    for (let time = open; time < close && time <= now; time += BAR_SECONDS) {
      const isDay = rthOpen <= time && time < rthClose;
      const size = isDay ? 13 : 5;
      drift = drift * 0.93 + (random() - 0.5) * size * 0.55;
      const move = Math.round(drift + (random() - 0.5) * size);
      const [top, bottom] = [Math.max(price, price + move), Math.min(price, price + move)];
      const wick = (): number => Math.floor(random() * random() * size * 0.9);
      bars.push({ time, open: price, high: top + wick(), low: bottom - wick(), close: price + move });
      price += move;
    }
  }
  return bars;
}

function walk(random: () => number): number {
  const draw = random();
  if (draw < 0.45) return 0;
  return (random() < 0.5 ? -1 : 1) * (draw > 0.97 ? 3 : 1);
}

/** Mulberry32: the same market at every load. */
function seeded(seed: number): () => number {
  let current = seed;
  return () => {
    current = (current + 0x6d2b79f5) | 0;
    let mixed = Math.imul(current ^ (current >>> 15), 1 | current);
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed;
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 4_294_967_296;
  };
}
