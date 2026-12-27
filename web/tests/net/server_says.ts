/** Messages as the server writes them, for one symbol that opens at `OPEN`. */

import { type Hello, type Live, PROTOCOL_VERSION, type Snap, type Status, type Trade } from "../../src/protocol.ts";
import { HOUR, OPEN, session } from "../data/build.ts";
import { CONTRACT, EMPTY_TRADE, MES } from "../fake_page.ts";

export const NOW_MS = (OPEN + HOUR) * 1000;
const NQ = { ...MES, symbol: "NQ", name: "E-mini Nasdaq-100", tickValue: 5, family: "NQ" };

export const hello = (change: Partial<Hello> = {}): Hello => ({
  t: "hello",
  version: PROTOCOL_VERSION,
  build: "test",
  nowMs: NOW_MS,
  canTrade: true,
  address: "127.0.0.1",
  isSimulated: false,
  instruments: [MES, NQ],
  defaultSymbol: "MES",
  ...change,
});

/** Three bars; the last one, from 6900.00 to 6902.50, is still running. */
export const snap = (seq: number, change: Partial<Snap> = {}): Snap => ({
  t: "snap",
  seq,
  symbol: "MES",
  nowMs: NOW_MS,
  contract: CONTRACT,
  roll: null,
  bars: { t: [(OPEN + HOUR - 600) / 300, 1, 1], o: [27_596, 0, 0], h: [1, 1, 1], l: [1, 1, 1], c: [4, 0, 10] },
  finalBar: OPEN + HOUR - 300,
  sessions: [session("2027-01-05", OPEN)],
  bid: 27_610,
  ask: 27_611,
  signal: null,
  ...change,
});

export const live = (seq: number, change: Partial<Live> = {}): Live => ({
  t: "live",
  seq,
  symbol: "MES",
  nowMs: NOW_MS,
  ...change,
});

/** The running bar of `snap` with another close. */
export const running = (close: number): Live["bars"] => [[OPEN + HOUR, 27_600, 27_640, 27_590, close]];

export const status = (change: Partial<Status> = {}): Status => ({
  t: "status",
  feed: "ready",
  reason: "",
  markets: { MES: { isOpen: true, until: OPEN + 23 * HOUR, isStale: false } },
  ...change,
});

export const trade = (change: Partial<Trade> = {}): Trade => ({ ...EMPTY_TRADE, ...change });
