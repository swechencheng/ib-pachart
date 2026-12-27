/**
 * Why a line must not be dropped at a price, or cannot be cancelled. The server refuses most of it as well, but only
 * after the finger has let go; and a waiting entry that is pulled through the market would be filled at once, which
 * nobody expects.
 */

import type { Side } from "../protocol.ts";
import { lineName, type OrderLine } from "../trade/lines.ts";
import type { Bracket } from "./worth.ts";

export interface MarketPrices {
  readonly last: number | null;
  readonly bid: number | null;
  readonly ask: number | null;
}

type Where = "above" | "below";

/** From then on the orders of the position belong to the server. */
export const CLOSING = "The position is being closed.";

/** A sentence for the trader, empty when he can cancel the line. The broker ends the exits of a trade together. */
export function cancelObstacle({ role, status, isWaiting }: OrderLine): string {
  if (status === "cancelling") return "It is being cancelled already.";
  if (status === "unknown") return "It is not known what became of this order.";
  if (role === "exit") return "The order that closes the position cannot be cancelled.";
  if (!isWaiting) return "";
  const why = role === "stop" ? "An entry never waits without a stop." : "Its stop would be cancelled with it.";
  return `${why} Cancel the entry.`;
}

/** A sentence for the trader, empty when the price is fine. */
export function objectionTo(line: OrderLine, price: number, market: MarketPrices, brackets: readonly Bracket[]): string {
  if (line.role === "entry") return misplacedEntry(line, price, brackets) || filledAtOnce(line, price, market);
  const isOpen = brackets.some((bracket) => bracket.isOpen);
  return (isOpen ? filledAtOnce(line, price, market) : "") || misplacedExit(line, price, brackets);
}

function misplacedEntry({ side }: OrderLine, price: number, brackets: readonly Bracket[]): string {
  const isBeyond = (limit: number | null, direction: number): boolean => limit !== null && (price - limit) * direction <= 0;
  if (brackets.some(({ stop }) => isBeyond(stop, side))) return `The entry must stay ${side === 1 ? "above" : "below"} its stop.`;
  if (brackets.some(({ target }) => isBeyond(target, -side))) return `The entry must stay ${side === 1 ? "below" : "above"} its target.`;
  return "";
}

/** As long as an entry waits, its exits have to stay on their side of it. When it is filled it is gone. */
function misplacedExit(line: OrderLine, price: number, brackets: readonly Bracket[]): string {
  const where = placeOf(line);
  const isFine = brackets.every(({ entry }) => entry === null || isBeside(price, entry, where));
  return isFine ? "" : `The ${lineName(line).toLowerCase()} must stay ${where} its entry.`;
}

function filledAtOnce(line: OrderLine, price: number, market: MarketPrices): string {
  const limit = nearestPrice(line, market);
  const where = placeOf(line);
  if (limit === null || isBeside(price, limit, where)) return "";
  const name = lineName(line).toLowerCase();
  return line.role === "entry"
    ? `A ${name} must stay ${where} the market. To get in now, use Fill now.`
    : `The ${name} must stay ${where} the market. To get out now, use Close.`;
}

/** Where an order waits for the market: a stop to buy above it, a limit to buy below it. */
function placeOf({ side, type }: OrderLine): Where {
  return (side === 1) === (type === "STP") ? "above" : "below";
}

function isBeside(price: number, limit: number, where: Where): boolean {
  return where === "above" ? price > limit : price < limit;
}

/** The first price at which the order would trade. A stop also reacts to a last price outside of the quote. */
function nearestPrice({ side, type }: OrderLine, { last, bid, ask }: MarketPrices): number | null {
  const quote = side === 1 ? ask : bid;
  if (quote === null || last === null) return quote ?? last;
  return type === "STP" ? farther(side, quote, last) : quote;
}

const farther = (side: Side, a: number, b: number): number => (side === 1 ? Math.max(a, b) : Math.min(a, b));
