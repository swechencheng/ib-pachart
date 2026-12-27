/**
 * Where an entry would get in and out, before anything is sent. The server decides by the same rules
 * (pachart/orders/setups.py) and has the last word.
 */

import type { Armed, ExitRule, Group, Side, Signal } from "../protocol.ts";
import { aimsOf, type ExitRole } from "../trade/exits.ts";
import { type Intent, isWayOut, riskOf } from "../trade/intent.ts";
import type { Way } from "./names.ts";

export interface Setup {
  readonly entry: number;
  readonly stop: number | null;
  readonly target: number | null;
}

export interface SetupFacts {
  readonly pad: Signal | null;
  readonly last: number | null;
  readonly bid: number | null;
  readonly ask: number | null;
  /** The price the trader has chosen for an order of his own. */
  readonly price: number | null;
  readonly rule: ExitRule;
  readonly intent: Intent;
  /** The groups of the shown contract. */
  readonly open: readonly Group[];
}

/** So near a stop behind the bars may be while the server has not said anything about them. */
const NEAREST_TICKS = 4;

/** Null while something is missing: the bar, the quote or the price. */
export function setupOf(way: Way, side: Side, facts: SetupFacts): Setup | null {
  const setup = way === "now" || way === "close" ? fromPad(way, side, facts) : byRule(way, side, facts);
  return setup === null ? null : withExits(setup, side, facts);
}

/** Where an armed entry would get in and out if its bar closed now. It keeps the rule it was armed with. */
export function setupOfArmed({ side, bar, rule }: Armed, facts: SetupFacts): Setup | null {
  // When its bar has just ended, it still belongs to that bar and not to the next one.
  const setup = fromPad(facts.pad?.now?.time === bar ? "now" : "close", side, facts);
  if (setup === null) return null;
  const { entry, stop } = setup;
  // The pad follows the rule of the ticket. Where the stop of another rule is, only the desk knows.
  const isKnown = stop !== null && rule.mode === facts.rule.mode && rule.ticks === facts.rule.ticks;
  const own = isKnown ? { entry, stop, target: targetOf(entry, stop, side, rule.r) } : { entry, stop: null, target: null };
  return withExits(own, side, facts);
}

/** A stop entry that the market has passed gets in at once, for the quote of its side. */
export function passedBy(quote: number | null, setup: Setup, side: Side): Setup {
  return quote === null || (quote - setup.entry) * side <= 0 ? setup : { ...setup, entry: quote };
}

/** Dollars that are lost at the stop; null when nothing limits the loss. */
export function riskOfSetup({ entry, stop }: Setup, side: Side, quantity: number, tickValue: number): number | null {
  if (stop === null || (entry - stop) * side <= 0) return null;
  return riskOf(entry, stop, quantity, tickValue);
}

function fromPad(way: "now" | "close", side: Side, { pad }: SetupFacts): Setup | null {
  const row = pad?.[way]?.[side === 1 ? "buy" : "sell"];
  if (row === undefined) return null;
  const [entry, stop, target] = row;
  return { entry, stop, target };
}

function byRule(way: "market" | "stop" | "limit", side: Side, { pad, last, bid, ask, price, rule }: SetupFacts): Setup | null {
  const quote = side === 1 ? ask : bid;
  const entry = way === "market" ? quote : price;
  if (entry === null) return null;
  // Nobody knows before what an order at the market is going to pay: the desk reckons its exits from the last price.
  const base = way === "market" ? (last ?? entry) : entry;
  const stop = base - side * distanceOf(base, side, pad, rule);
  return { entry, stop, target: targetOf(base, stop, side, rule.r) };
}

/**
 * How far the stop is away from an entry that does not stand behind a signal bar. It belongs beyond the bars; where that is the
 * wrong side of the entry or so near that the noise reaches it, the fixed distance is taken, but none within the noise either.
 * `exits_for` on the server is the same rule, and tests/exit_cases.json holds the two together.
 */
function distanceOf(base: number, side: Side, pad: Signal | null, { mode, ticks }: ExitRule): number {
  if (mode === "ticks") return ticks;
  const nearest = pad?.nearest ?? NEAREST_TICKS;
  const structure = beyondBars(base, side, pad);
  return structure >= nearest ? structure : Math.max(ticks, nearest);
}

/** The farther one of the stops behind the last bar and behind the running one lies beyond both. 0: there is none. */
function beyondBars(base: number, side: Side, pad: Signal | null): number {
  const bars = [pad?.now, pad?.close].filter((bar) => bar != null);
  return Math.max(0, ...bars.map((bar) => (base - bar[side === 1 ? "buy" : "sell"][1]) * side));
}

function targetOf(entry: number, stop: number, side: Side, r: number): number | null {
  return r > 0 ? entry + side * Math.max(1, Math.floor(Math.abs(entry - stop) * r)) : null;
}

function withExits(setup: Setup, side: Side, { intent, open }: SetupFacts): Setup {
  if (isWayOut(intent)) return { entry: setup.entry, stop: null, target: null };
  return intent === "add" ? withExitsOfPosition(setup, side, open) : setup;
}

/** New contracts leave together with those that are there, at the tightest stop and the nearest target. */
function withExitsOfPosition(byRule: Setup, side: Side, open: readonly Group[]): Setup {
  const pricesOf = (role: ExitRole): readonly number[] => aimsOf(open, role).map((aim) => aim * side);
  const [stops, targets] = [pricesOf("stop"), pricesOf("target")];
  const stop = stops.length === 0 ? byRule.stop : Math.max(...stops) * side;
  if (targets.length > 0) return { ...byRule, stop, target: Math.min(...targets) * side };
  // The trader wants no target where he has a stop and nothing else.
  return { ...byRule, stop, target: stops.length > 0 ? null : byRule.target };
}
