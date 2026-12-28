/**
 * The messages between server and page. docs/protocol.md explains when each one is sent;
 * pachart/server/protocol.py is the other end of this file.
 *
 * Prices are whole ticks, times are epoch seconds (UTC), unless a name ends in `Ms`.
 */

export const PROTOCOL_VERSION = 2;

export type AccountKind = "paper" | "real";
export type LinkState = "ready" | "degraded" | "connecting" | "down";
/** +1 buys, -1 sells. */
export type Side = 1 | -1;
export type StopMode = "swing" | "bar" | "ticks";
export type Trail = "off" | "bar" | "swing";
export type Role = "entry" | "stop" | "target" | "exit";
export type OrderType = "STP" | "LMT" | "MKT";
export type NoteLevel = "info" | "good" | "warn" | "bad";

/**
 * How the panel wants exits: the kind of stop, the fixed distance (for `ticks`, and where the bars give no sensible stop), and
 * the target as a multiple of the risk (0 = none).
 */
export interface ExitRule {
  readonly mode: StopMode;
  readonly ticks: number;
  readonly r: number;
}

// --- server to page -------------------------------------------------------------------------------------

export interface Hello {
  readonly t: "hello";
  readonly version: number;
  /** Changes with every build of the page: a page of another build reloads itself. */
  readonly build: string;
  readonly nowMs: number;
  /** Whether this address may trade. Without it no trade message is ever sent. */
  readonly canTrade: boolean;
  /** The address the server sees, for the hint how to allow trading. */
  readonly address: string;
  readonly isSimulated: boolean;
  readonly instruments: readonly InstrumentInfo[];
  readonly defaultSymbol: string;
}

export interface InstrumentInfo {
  readonly symbol: string;
  readonly name: string;
  readonly tickSize: number;
  readonly decimals: number;
  /** Dollars per tick and contract. */
  readonly tickValue: number;
  /** Instruments of one family have the same prices and share drawings: ES with MES, NQ with MNQ. */
  readonly family: string;
}

/** Everything about one symbol. The live messages of the same symbol continue from here. */
export interface Snap {
  readonly t: "snap";
  readonly seq: number;
  readonly symbol: string;
  readonly nowMs: number;
  readonly contract: ContractInfo;
  readonly roll: RollInfo | null;
  readonly bars: BarColumns;
  /** Start of the newest bar that is final for trading, 0 when there is none. */
  readonly finalBar: number;
  /** Oldest first; covers all bars and reaches a few sessions into the future. */
  readonly sessions: readonly SessionRow[];
  readonly bid: number | null;
  readonly ask: number | null;
  readonly signal: Signal | null;
}

export interface ContractInfo {
  readonly id: number;
  /** For example "MESH7". */
  readonly name: string;
  /** "YYYYMM". */
  readonly month: string;
}

export interface RollInfo {
  /** The first trade date of the next contract, "YYYY-MM-DD". */
  readonly date: string;
  readonly next: string;
  /** `planned`: some days away. `waiting`: due, but a position or an order holds it back. */
  readonly state: "planned" | "waiting";
}

/**
 * Five-minute bars, oldest first, packed into small numbers. `t`: the first start time divided by 300, then the
 * distance to the previous bar in units of 300 s. `o`: the first open, then open minus the previous close.
 * `c`: close minus open. `h`: high above the body. `l`: low below the body.
 */
export interface BarColumns {
  readonly t: readonly number[];
  readonly o: readonly number[];
  readonly h: readonly number[];
  readonly l: readonly number[];
  readonly c: readonly number[];
}

/** Trade date "YYYY-MM-DD", open, close, open and close of regular hours (0 and 0 on a day without them). */
export type SessionRow = readonly [string, number, number, number, number];

/** Start time, open, high, low, close. */
export type BarRow = readonly [number, number, number, number, number];

/** What changed since the previous message with `seq - 1`. Absent fields did not change. */
export interface Live {
  readonly t: "live";
  readonly seq: number;
  readonly symbol: string;
  readonly nowMs: number;
  /** Bars to put in place, oldest first; usually only the one in progress. */
  readonly bars?: readonly BarRow[];
  readonly finalBar?: number;
  /** Bid and ask. */
  readonly quote?: readonly [number | null, number | null];
  readonly signal?: Signal | null;
}

/** Prices for the signal pad under the rule of this page: from the newest final bar and from the running one. */
export interface Signal {
  readonly now: SignalBar | null;
  readonly close: SignalBar | null;
  /** So many ticks at least are between any other entry and a stop behind the bars: half of an average bar. */
  readonly nearest: number;
}

export interface SignalBar {
  readonly time: number;
  readonly buy: SetupRow;
  readonly sell: SetupRow;
}

/** Entry, stop, target. */
export type SetupRow = readonly [number, number, number | null];

export interface Status {
  readonly t: "status";
  readonly feed: LinkState;
  /** Short text for people, empty when all is well. */
  readonly reason: string;
  readonly markets: Readonly<Record<string, MarketStatus>>;
}

export interface MarketStatus {
  readonly isOpen: boolean;
  /** When that changes next. */
  readonly until: number;
  /** The market is open, but no price has arrived for a while. */
  readonly isStale: boolean;
}

/** The desk of the active account, always complete. Only for pages that may trade. */
export interface Trade {
  readonly t: "trade";
  readonly account: AccountKind;
  readonly link: LinkState;
  readonly reason: string;
  /** The other account, when it has open trades or a bad warning. */
  readonly other: OtherAccount | null;
  readonly positions: readonly Position[];
  readonly groups: readonly Group[];
  readonly armed: readonly Armed[];
  /** Fills of this and the previous trade date, oldest first. */
  readonly fills: readonly Fill[];
  readonly day: Day;
  readonly flatten: { readonly at: number; readonly isKept: boolean } | null;
  readonly alerts: readonly Alert[];
  readonly limits: Limits;
}

export interface OtherAccount {
  readonly account: AccountKind;
  /** Its worst warning, and what is open in it. */
  readonly text: string;
  /** The trader has to look at it now: a trade may have lost its stop. */
  readonly isBad: boolean;
}

export interface Position {
  readonly symbol: string;
  readonly contractId: number;
  readonly contract: string;
  /** Signed. */
  readonly quantity: number;
  /** Average entry in ticks, not rounded. */
  readonly average: number;
  /** The account's position in this contract when it differs from ours. */
  readonly atBroker: number | null;
}

export interface Group {
  readonly id: string;
  readonly symbol: string;
  readonly contractId: number;
  readonly side: Side;
  readonly quantity: number;
  readonly open: number;
  readonly created: number;
  readonly trail: Trail;
  /** All of it is being closed. */
  readonly isClosing: boolean;
  /** A part of it is being closed, the rest stays open. */
  readonly isShrinking: boolean;
  readonly legs: readonly Leg[];
}

export interface Leg {
  readonly orderId: number;
  readonly role: Role;
  readonly side: Side;
  readonly type: OrderType;
  readonly quantity: number;
  readonly filled: number;
  /** Confirmed by the broker. */
  readonly price: number | null;
  /** The wished price while it differs from the confirmed one. */
  readonly asked: number | null;
  /** `pending`: the broker has it, the exchange has not taken it yet, which can last a whole weekend. */
  readonly status: "sending" | "pending" | "held" | "working" | "changing" | "cancelling" | "unknown";
  readonly note: string;
}

export interface Armed {
  readonly id: string;
  readonly symbol: string;
  readonly side: Side;
  readonly quantity: number;
  readonly bar: number;
  readonly rule: ExitRule;
  readonly reverse: boolean;
}

export interface Fill {
  readonly id: string;
  readonly symbol: string;
  readonly contractId: number;
  readonly time: number;
  readonly side: Side;
  readonly quantity: number;
  readonly price: number;
  readonly role: Role;
}

/** `trades` have ended on the trade date, from flat to flat. The dollars are of all contracts closed on it, after commission. */
export interface Day {
  readonly date: string;
  readonly realized: number;
  readonly commission: number;
  readonly trades: number;
  readonly losers: number;
  /** Why new entries are refused, empty when they are not. */
  readonly blocked: string;
  /** A limit has been reached, and the trader trades on all the same. */
  readonly isLifted: boolean;
}

export interface Alert {
  /**
   * `overdue`: the market is beyond a stop that was not filled, and the desk closes the group by itself.
   * `stranger`: orders of a trade are alive at the broker, but the ledger does not know them. The desk leaves them alone.
   * `opposed`: trades against each other are open in one contract, so that their sum is a smaller position or none.
   * `mismatch`: the account holds something else than our trades make.
   * `retired`: a trade is open in a symbol that is not configured any more.
   */
  readonly kind: "unprotected" | "unknown" | "opposed" | "stranger" | "overdue" | "roll" | "mismatch" | "retired" | "flatten";
  /** A group id, or a symbol for `opposed`, `roll`, `mismatch`, `retired` and `flatten`. */
  readonly subject: string;
  readonly level: NoteLevel;
  readonly text: string;
  /**
   * What `cancel` needs so that all orders of a `stranger` end: an entry that waits takes its exits with it. Empty when they are being
   * cancelled already, and for every other kind.
   */
  readonly orderIds: readonly number[];
  /**
   * For a `mismatch` in which the account holds fewer contracts in the direction of our position: what `closedElsewhere` needs when the
   * trader has closed them in another program. null when nobody can say that: the account holds more, or an order of ours is in doubt.
   */
  readonly missing: Missing | null;
}

/** So many contracts of our position the account does not hold. */
export interface Missing {
  readonly contractId: number;
  readonly quantity: number;
}

export interface Limits {
  readonly maxContracts: number;
  readonly canOverride: boolean;
  /** What the panel starts with. */
  readonly quantity: number;
  /** What differs with the index, for every symbol the server knows. */
  readonly symbols: Readonly<Record<string, SymbolLimits>>;
}

export interface SymbolLimits {
  /** How far the market may be beyond a stop entry, or a limit entry beyond the market. The server refuses it when it is more. */
  readonly maxChaseTicks: number;
  /** What the panel starts with. */
  readonly rule: ExitRule;
}

/** The answer to a command. `ok` means that the server accepted it and sent the orders. */
export interface Ack {
  readonly t: "ack";
  readonly id: string;
  readonly ok: boolean;
  /** For example "stale_price"; empty when ok. */
  readonly code: string;
  readonly text: string;
}

/** Something to show once. */
export interface Note {
  readonly t: "note";
  readonly level: NoteLevel;
  readonly text: string;
  readonly nowMs: number;
}

export interface Pong {
  readonly t: "pong";
  /** The value of the ping. */
  readonly echoMs: number;
  readonly nowMs: number;
}

export type ServerMessage = Hello | Snap | Live | Status | Trade | Ack | Note | Pong;

// --- page to server -------------------------------------------------------------------------------------

/** Show this symbol from now on; the answer is a snapshot. Also sent when the exit rule of the panel changes. */
export interface Watch {
  readonly t: "watch";
  readonly symbol: string;
  readonly rule: ExitRule;
  /** Also answer with a snapshot when the symbol is already the watched one. */
  readonly fresh: boolean;
}

export interface Ping {
  readonly t: "ping";
  readonly echoMs: number;
}

/** Switch the server to the other account. `to: "real"` needs `isConfirmed`. */
export interface SwitchAccount {
  readonly t: "account";
  readonly id: string;
  /** Server time when the button was pressed, as the page knows it. The same in the next two. */
  readonly atMs: number;
  readonly to: AccountKind;
  readonly isConfirmed: boolean;
}

/** Roll a symbol now although it was held back. */
export interface RollNow {
  readonly t: "roll";
  readonly id: string;
  readonly atMs: number;
  readonly symbol: string;
}

export interface CommandMessage {
  readonly t: "cmd";
  /** Chosen by the page, unique; a repeated id is answered but not carried out again. */
  readonly id: string;
  /** The account the page showed when the button was pressed. */
  readonly account: AccountKind;
  readonly atMs: number;
  readonly cmd: Command;
}

interface Entry {
  readonly symbol: string;
  readonly contractId: number;
  /** Our signed position the page showed. */
  readonly position: number;
  readonly quantity: number;
}

export type Command =
  | (Entry & {
      readonly c: "signal";
      readonly side: Side;
      readonly when: "now" | "close";
      readonly bar: number;
      readonly entry: number;
      readonly stop: number;
      readonly rule: ExitRule;
      readonly reverse: boolean;
    })
  | (Entry & { readonly c: "market"; readonly side: Side; readonly rule: ExitRule; readonly reverse: boolean })
  | (Entry & {
      readonly c: "at";
      readonly side: Side;
      readonly type: "STP" | "LMT";
      readonly price: number;
      readonly rule: ExitRule;
      readonly stop: number | null;
      readonly target: number | null;
      readonly reverse: boolean;
    })
  | (Entry & { readonly c: "pair"; readonly upper: number; readonly lower: number })
  | { readonly c: "disarm"; readonly id: string }
  | { readonly c: "move"; readonly orderIds: readonly number[]; readonly price: number }
  | { readonly c: "cancel"; readonly orderIds: readonly number[]; readonly force: boolean }
  | { readonly c: "toMarket"; readonly orderId: number }
  | { readonly c: "close"; readonly symbol: string; readonly position: number; readonly quantity: number | null }
  | { readonly c: "flatten"; readonly symbol: string }
  | { readonly c: "breakEven"; readonly symbol: string }
  | { readonly c: "trail"; readonly symbol: string; readonly mode: Trail }
  | { readonly c: "protect"; readonly groupId: string; readonly rule: ExitRule; readonly stop: number | null }
  | { readonly c: "settle"; readonly groupId: string; readonly orderId: number | null; readonly price: number | null }
  | { readonly c: "closedElsewhere"; readonly contractId: number; readonly quantity: number; readonly price: number }
  | { readonly c: "keepPosition"; readonly keep: boolean }
  | { readonly c: "override" };

export type ClientMessage = Watch | Ping | SwitchAccount | RollNow | CommandMessage;
