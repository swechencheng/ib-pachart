/**
 * Everything the trader can do, once: the panel and the lines on the chart call the same functions. Each one reads
 * what the page shows at this moment, asks when it is dangerous, sends one command and reports a refusal.
 * They resolve with whether the server accepted.
 */

import { moneyText, priceText } from "../format.ts";
import { server } from "../net/api.ts";
import type { AccountKind, Ack, Command, ExitRule, InstrumentInfo, Side, Trail } from "../protocol.ts";
import { chosenQuantity, exitRule, isReversing } from "../settings.ts";
import { askTrader, canTrade, market, notify, pad, position, trade } from "../state.ts";
import { isLooser } from "./intent.ts";
import type { OrderLine } from "./lines.ts";

const FALLBACK_RULE: ExitRule = { mode: "swing", ticks: 20, r: 2 };

/** Contracts of the next entry: chosen here, else the server's default. */
export function quantityNow(): number {
  const limits = trade.value?.limits;
  const wanted = chosenQuantity.value ?? limits?.quantity ?? 1;
  return limits === undefined ? wanted : Math.min(wanted, limits.maxContracts);
}

export function ruleNow(): ExitRule {
  return exitRule.value ?? trade.value?.limits.rule ?? FALLBACK_RULE;
}

/** The stop order beyond the last final bar at once, or beyond the running bar when it has closed. */
export async function enterSignal(side: Side, when: "now" | "close"): Promise<boolean> {
  const bar = pad.value?.[when];
  const base = entryBase();
  if (bar === null || bar === undefined || base === null) return false;
  const [entry, stop] = side === 1 ? bar.buy : bar.sell;
  const reverse = isReversing.value;
  return await send({ c: "signal", ...base, side, when, bar: bar.time, entry, stop, rule: ruleNow(), reverse });
}

export async function disarm(id: string): Promise<boolean> {
  return await send({ c: "disarm", id });
}

export async function enterMarket(side: Side): Promise<boolean> {
  const base = entryBase();
  if (base === null) return false;
  return await send({ c: "market", ...base, side, rule: ruleNow(), reverse: isReversing.value });
}

export async function enterAt(side: Side, type: "STP" | "LMT", price: number): Promise<boolean> {
  const base = entryBase();
  if (base === null) return false;
  const reverse = isReversing.value;
  return await send({ c: "at", ...base, side, type, price, rule: ruleNow(), stop: null, target: null, reverse });
}

/** A buy stop above and a sell stop below; each is the protective stop of the other. */
export async function enterPair(upper: number, lower: number): Promise<boolean> {
  const base = entryBase();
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
  const isProtecting = line.role === "stop" && line.status !== "held";
  const isAgreed =
    !isProtecting ||
    (await askTrader({
      title: "Remove the stop?",
      text: "The position stays open and nothing limits its loss.",
      yes: "Remove the stop",
      isHeld: false,
    }));
  return isAgreed && (await send({ c: "cancel", orderIds: line.orderIds, force: isProtecting }));
}

/** Turn a waiting entry into a market order. */
export async function fillNow(orderId: number): Promise<boolean> {
  return await send({ c: "toMarket", orderId });
}

/** Close the whole position, or `quantity` contracts of it. */
export async function closePosition(quantity: number | null): Promise<boolean> {
  const open = position.value;
  if (open === null) return false;
  return await send({ c: "close", symbol: open.symbol, position: open.quantity, quantity });
}

/** Cancel every entry of a symbol and close what is open. */
export async function flatten(symbol: string): Promise<boolean> {
  return await send({ c: "flatten", symbol });
}

export async function breakEven(): Promise<boolean> {
  const symbol = market.value?.symbol;
  return symbol !== undefined && (await send({ c: "breakEven", symbol }));
}

export async function setTrail(mode: Trail): Promise<boolean> {
  const symbol = market.value?.symbol;
  return symbol !== undefined && (await send({ c: "trail", symbol, mode }));
}

/** Give a position without a stop a new one, by the rule of the ticket. */
export async function protect(groupId: string): Promise<boolean> {
  return await send({ c: "protect", groupId, rule: ruleNow(), stop: null });
}

/** Tell the server what became of an order the broker no longer knows: filled at `price`, or gone (null). */
export async function settle(groupId: string, orderId: number | null, price: number | null): Promise<boolean> {
  return await send({ c: "settle", groupId, orderId, price });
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

function entryBase(): { symbol: string; contractId: number; position: number; quantity: number } | null {
  const shown = market.value;
  if (shown === null || !canTrade.value) return null;
  return {
    symbol: shown.symbol,
    contractId: shown.contract.id,
    position: position.value?.quantity ?? 0,
    quantity: quantityNow(),
  };
}

async function mayMove(line: OrderLine, price: number): Promise<boolean> {
  const shown = market.value;
  if (line.role !== "stop" || line.price === null || shown === null) return true;
  if (!isLooser(line.side, line.price, price)) return true;
  return await askTrader({
    title: "Move the stop further away?",
    text: moreRiskText(line, price, shown.instrument),
    yes: "Move the stop",
    isHeld: false,
  });
}

function moreRiskText(line: OrderLine, price: number, instrument: InstrumentInfo): string {
  const more = Math.abs(price - (line.price ?? price)) * line.quantity * instrument.tickValue;
  return `From ${priceText(line.price ?? price, instrument)} to ${priceText(price, instrument)}. That risks ${moneyText(more)} more.`;
}

async function send(command: Command): Promise<boolean> {
  return report(await server().command(command));
}

function report(ack: Ack): boolean {
  if (!ack.ok) notify(ack.code === "unknown_outcome" ? "bad" : "warn", ack.text || `Refused: ${ack.code}`);
  return ack.ok;
}
