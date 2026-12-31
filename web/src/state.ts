/**
 * What the page knows, as signals. `net/` writes what the server said; the rest is written where the trader
 * chooses it. Values are replaced, never changed in place. The bars are not here, they change too often:
 * see data/types.ts. Choices that outlive the page are in settings.ts.
 */

import { computed, type ReadonlySignal, signal } from "@preact/signals";
import type {
  ContractInfo,
  Hello,
  InstrumentInfo,
  MarketStatus,
  NoteLevel,
  Position,
  RollInfo,
  Side,
  Signal,
  Status,
  Trade,
} from "./protocol.ts";

// --- the server's part ----------------------------------------------------------------------------------

/** `lost` keeps the old data on the screen, marked as old. */
export type Connection = "opening" | "live" | "lost";

/** What the charts show. Changes with the symbol and with a roll. */
export interface Market {
  readonly symbol: string;
  readonly instrument: InstrumentInfo;
  readonly contract: ContractInfo;
  readonly roll: RollInfo | null;
}

export const connection = signal<Connection>("opening");
export const hello = signal<Hello | null>(null);
export const status = signal<Status | null>(null);
export const trade = signal<Trade | null>(null);
export const market = signal<Market | null>(null);
/** In ticks; exact, not eased. */
export const lastPrice = signal<number | null>(null);
export const bid = signal<number | null>(null);
export const ask = signal<number | null>(null);
/** Entry, stop and target of the signal pad, computed by the server. */
export const pad = signal<Signal | null>(null);

export const canTrade = computed(() => hello.value?.canTrade ?? false);

/** Whether the market on the charts is open, and until when. */
export const marketStatus = computed<MarketStatus | undefined>(() => status.value?.markets[market.value?.symbol ?? ""]);

/** Our position in the contract on the charts. */
export const position = computed<Position | null>(() => {
  const contractId = market.value?.contract.id;
  return trade.value?.positions.find((item) => item.contractId === contractId) ?? null;
});

// --- the screen -----------------------------------------------------------------------------------------

export type Layout = "wide" | "middle" | "phone";

/** Lines that show what a button would do while the pointer is on it. */
export interface Preview {
  readonly side: Side;
  readonly entry: number;
  readonly stop: number | null;
  readonly target: number | null;
  /** Contracts, and whether an entry against the position opens the opposite one. An armed entry keeps what it was armed with. */
  readonly quantity: number;
  readonly isReversing: boolean;
}

/** The two prices of a breakout pair that is being set up. */
export interface PairDraft {
  readonly upper: number;
  readonly lower: number;
}

/** Something the trader has to confirm before it happens. */
export interface Question {
  readonly title: string;
  /** A signal where it has to follow what happens while the question is open. */
  readonly text: string | ReadonlySignal<string>;
  /** What the key that goes on says, for example "Move the stop". */
  readonly yes: string;
  /** The key must be held for a second. */
  readonly isHeld: boolean;
  readonly answer: (isYes: boolean) => void;
}

export interface Toast {
  readonly id: number;
  readonly level: NoteLevel;
  readonly text: string;
}

export const layout = signal<Layout>("wide");
/** A phone shows the chart alone until the trader opens the panel. Every other screen has room for both. */
export const isPanelOpen = signal(false);
export const isPanelShown = computed(() => canTrade.value && (layout.value !== "phone" || isPanelOpen.value));
export const preview = signal<Preview | null>(null);
/** The price in the field "Price" of the ticket; also a line on the chart that can be dragged. */
export const draftPrice = signal<number | null>(null);
export const draftPair = signal<PairDraft | null>(null);
/** The drawing tool in use, null when there is none. */
export const activeTool = signal<string | null>(null);
export const toasts = signal<readonly Toast[]>([]);
export const question = signal<Question | null>(null);

const TOAST_MS: Readonly<Record<NoteLevel, number>> = { info: 4000, good: 4000, warn: 7000, bad: 12000 };
const MAX_TOASTS = 4;
let lastToastId = 0;

/** Say something once. Bad news stays longer. */
export function notify(level: NoteLevel, text: string): void {
  const toast: Toast = { id: ++lastToastId, level, text };
  toasts.value = [...toasts.value, toast].slice(-MAX_TOASTS);
  setTimeout(() => dismissToast(toast.id), TOAST_MS[level]);
}

/** Show a dialog and wait for the answer. A new question answers an open one with no. */
export function askTrader(asked: Omit<Question, "answer">): Promise<boolean> {
  question.peek()?.answer(false);
  return new Promise((resolve) => {
    const answer = (isYes: boolean): void => {
      question.value = null;
      resolve(isYes);
    };
    question.value = { ...asked, answer };
  });
}

export function dismissToast(id: number): void {
  toasts.value = toasts.value.filter((toast) => toast.id !== id);
}
