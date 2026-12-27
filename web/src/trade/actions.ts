/**
 * Everything the trader can do, once: the panel and the lines on the chart call the same functions. Each one reads
 * what the page shows at this moment, asks when it is dangerous, sends one command and reports a refusal.
 * They resolve with whether the server accepted.
 */

import { computed } from "@preact/signals";
import { moneyText, priceText } from "../format.ts";
import { server } from "../net/api.ts";
import type {
  AccountKind,
  Ack,
  Command,
  ExitRule,
  InstrumentInfo,
  Missing,
  Position,
  Side,
  Signal,
  Trail,
} from "../protocol.ts";
import { chosenQuantity, isReversing } from "../settings.ts";
import { askTrader, canTrade, type Market, market, notify, pad, position, trade } from "../state.ts";
import { isLooser } from "./intent.ts";
import type { OrderLine } from "./lines.ts";
import { ruleNow, ruleOf } from "./rule.ts";

/**
 * What an entry is made of. A key that has to do what it said when it went down hands over what it showed then;
 * otherwise the state at the moment of the call counts.
 */
export interface Shown {
  readonly market: Market | null;
  readonly position: Position | null;
  readonly pad: Signal | null;
  readonly quantity: number;
  readonly rule: ExitRule;
  readonly isReversing: boolean;
}

export function shownNow(): Shown {
  return {
    market: market.value,
    position: position.value,
    pad: pad.value,
    quantity: quantityNow(),
    rule: ruleNow(),
    isReversing: isReversing.value,
  };
}

/** Whether the account is still the one a key was pressed for. The same order in the other one is another order. */
export function isStillOn(account: AccountKind | undefined): boolean {
  if (trade.peek()?.account === account) return true;
  notify("warn", "The account has changed. Nothing was sent.");
  return false;
}

/** Contracts of the next entry: chosen here, else the server's default. */
export function quantityNow(): number {
  const limits = trade.value?.limits;
  const wanted = chosenQuantity.value ?? limits?.quantity ?? 1;
  return limits === undefined ? wanted : Math.min(wanted, limits.maxContracts);
}

/** The stop order beyond the last final bar at once, or beyond the running bar when it has closed. */
export async function enterSignal(side: Side, when: "now" | "close", shown: Shown = shownNow()): Promise<boolean> {
  const bar = shown.pad?.[when];
  const base = entryBase(shown);
  if (bar === null || bar === undefined || base === null) return false;
  const [entry, stop] = side === 1 ? bar.buy : bar.sell;
  const { rule, isReversing: reverse } = shown;
  return await send({ c: "signal", ...base, side, when, bar: bar.time, entry, stop, rule, reverse });
}

export async function disarm(id: string): Promise<boolean> {
  return await send({ c: "disarm", id });
}

export async function enterMarket(side: Side, shown: Shown = shownNow()): Promise<boolean> {
  const base = entryBase(shown);
  if (base === null) return false;
  return await send({ c: "market", ...base, side, rule: shown.rule, reverse: shown.isReversing });
}

export async function enterAt(
  side: Side,
  type: "STP" | "LMT",
  price: number,
  shown: Shown = shownNow(),
): Promise<boolean> {
  const base = entryBase(shown);
  if (base === null) return false;
  const { rule, isReversing: reverse } = shown;
  return await send({ c: "at", ...base, side, type, price, rule, stop: null, target: null, reverse });
}

/** A buy stop above and a sell stop below; each is the protective stop of the other. */
export async function enterPair(upper: number, lower: number, shown: Shown = shownNow()): Promise<boolean> {
  const base = entryBase(shown);
  return base !== null && (await send({ c: "pair", ...base, upper, lower }));
}

/** Move all orders of a line. A stop that protects less than before has to be confirmed. */
export async function moveLine(line: OrderLine, price: number): Promise<boolean> {
  if (price === (line.asked ?? line.price)) return false;
  if (!(await mayMove(line, price))) return false;
  return await send({ c: "move", orderIds: line.orderIds, price });
}

/** Cancel all orders of a line. Taking away the stop of an open position has to be confirmed. */
export async function cancelLine(line: OrderLine): Promise<boolean> {
  const isProtecting = line.role === "stop" && !line.isWaiting;
  const isAgreed =
    !isProtecting ||
    (await askTrader({
      title: "Remove the stop?",
      text: `${hasTarget(line) ? "The broker cancels its target as well. " : ""}The position stays open and nothing limits its loss.`,
      yes: "Remove the stop",
      isHeld: false,
    }));
  return isAgreed && (await send({ c: "cancel", orderIds: line.orderIds, force: isProtecting }));
}

function hasTarget({ groupIds }: OrderLine): boolean {
  const groups = trade.peek()?.groups ?? [];
  return groups.some(({ id, legs }) => groupIds.includes(id) && legs.some(({ role }) => role === "target"));
}

/** Cancel orders of ours that the ledger does not know. Nobody here can tell whether they still protect something. */
export async function cancelStrangers(orderIds: readonly number[]): Promise<boolean> {
  const isAgreed = await askTrader({
    title: "Remove the orders?",
    text: "If they protect a position that the account still holds, nothing limits its loss any more.",
    yes: "Remove the orders",
    isHeld: false,
  });
  // The yes was for orders without a trade, not for the stop of a position that the ledger has come to know.
  return isAgreed && (await send({ c: "cancel", orderIds, force: false }));
}

/** Turn a waiting entry into a market order. */
export async function fillNow(orderId: number): Promise<boolean> {
  return await send({ c: "toMarket", orderId });
}

/** Close the whole position, or `quantity` contracts of it. */
export async function closePosition(quantity: number | null, shown: Shown = shownNow()): Promise<boolean> {
  const open = shown.position;
  if (open === null) return false;
  return await send({ c: "close", symbol: open.symbol, position: open.quantity, quantity });
}

/** Cancel every entry of a symbol and close what is open. */
export async function flatten(symbol: string): Promise<boolean> {
  return await send({ c: "flatten", symbol });
}

export async function breakEven(shown: Shown = shownNow()): Promise<boolean> {
  const symbol = shown.market?.symbol;
  return symbol !== undefined && (await send({ c: "breakEven", symbol }));
}

export async function setTrail(mode: Trail, shown: Shown = shownNow()): Promise<boolean> {
  const symbol = shown.market?.symbol;
  return symbol !== undefined && (await send({ c: "trail", symbol, mode }));
}

/** Give a position without a stop a new one, by the rule of the ticket. The trade may be in another index than the charts. */
export async function protect(groupId: string): Promise<boolean> {
  const symbol = trade.peek()?.groups.find(({ id }) => id === groupId)?.symbol;
  const rule = symbol === undefined ? ruleNow() : ruleOf(symbol);
  return await send({ c: "protect", groupId, rule, stop: null });
}

/** Tell the server what became of an order the broker no longer knows: filled at `price`, or gone (null). */
export async function settle(groupId: string, orderId: number | null, price: number | null): Promise<boolean> {
  return await send({ c: "settle", groupId, orderId, price });
}

/** Tell the server that these contracts of a position were closed in another program, at `price`. */
export async function closedElsewhere({ contractId, quantity }: Missing, price: number): Promise<boolean> {
  return await send({ c: "closedElsewhere", contractId, quantity, price });
}

export async function keepPosition(keep: boolean): Promise<boolean> {
  return await send({ c: "keepPosition", keep });
}

/** Trade on although a limit of the day has been reached. */
export async function overrideLimits(): Promise<boolean> {
  return await send({ c: "override" });
}

export async function rollNow(symbol: string): Promise<boolean> {
  return report(await server().rollNow(symbol));
}

/** The real account needs a dialog and a key that is held for a second. */
export async function switchAccount(to: AccountKind): Promise<boolean> {
  const isConfirmed =
    to === "real" &&
    (await askTrader({
      title: "Trade the real account?",
      text: "From now on every order is sent with real money. Open trades on the paper account stay managed.",
      yes: "Hold to use the real account",
      isHeld: true,
    }));
  if (to === "real" && !isConfirmed) return false;
  return report(await server().switchAccount(to, isConfirmed));
}

function entryBase(shown: Shown): { symbol: string; contractId: number; position: number; quantity: number } | null {
  const { market: on, position: open, quantity } = shown;
  if (on === null || !canTrade.value) return null;
  return { symbol: on.symbol, contractId: on.contract.id, position: open?.quantity ?? 0, quantity };
}

async function mayMove(line: OrderLine, price: number): Promise<boolean> {
  const shown = market.value;
  if (line.role !== "stop" || line.price === null || shown === null) return true;
  if (!isLooser(line.side, line.price, price)) return true;
  return await askTrader({
    title: "Move the stop further away?",
    text: computed(() => moreRiskText(line, price, shown.instrument)),
    yes: "Move the stop",
    isHeld: false,
  });
}

/** What a yes would do now: the stop can trail while the question is open. */
function moreRiskText(line: OrderLine, price: number, instrument: InstrumentInfo): string {
  const stops = ordersNow(line);
  const from = [...new Set(stops.map((stop) => priceText(stop.price, instrument)))].join(" and ");
  const more = stops.reduce((sum, stop) => sum + Math.abs(price - stop.price) * stop.quantity, 0) * instrument.tickValue;
  return `From ${from} to ${priceText(price, instrument)}. That risks ${moneyText(more)} more.`;
}

/** Where the orders of a line are now; when they are gone, where the line has shown them. */
function ordersNow({ orderIds, price, quantity }: OrderLine): readonly { price: number; quantity: number }[] {
  const legs = trade.value?.groups.flatMap((group) => group.legs.filter(({ orderId }) => orderIds.includes(orderId))) ?? [];
  const living = legs.flatMap((leg) => (leg.price === null ? [] : [{ price: leg.price, quantity: leg.quantity - leg.filled }]));
  return living.length > 0 || price === null ? living : [{ price, quantity }];
}

async function send(command: Command): Promise<boolean> {
  return report(await server().command(command));
}

function report(ack: Ack): boolean {
  if (!ack.ok) notify(ack.code === "unknown_outcome" ? "bad" : "warn", ack.text || `Refused: ${ack.code}`);
  return ack.ok;
}
