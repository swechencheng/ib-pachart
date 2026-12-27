/**
 * Where an entry would get in and out, before anything is sent. The server decides by the same rules
 * (pachart/orders/setups.py) and has the last word.
 */

import type { Armed, ExitRule, Group, Side, Signal } from "../protocol.ts";
import { type Intent, riskOf } from "../trade/intent.ts";
import { type ExitRole, workingExits } from "./exits.ts";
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
  const structure = rule.mode === "ticks" ? null : (fromPadStop(pad, side) ?? null);
  const isUsable = structure !== null && (base - structure) * side > 0;
  const stop = isUsable ? structure : base - side * rule.ticks;
  return { entry, stop, target: targetOf(base, stop, side, rule.r) };
}

/** The stop behind the final bars is the same for every entry. */
function fromPadStop(pad: Signal | null, side: Side): number | undefined {
  return pad?.now?.[side === 1 ? "buy" : "sell"][1];
}

function targetOf(entry: number, stop: number, side: Side, r: number): number | null {
  return r > 0 ? entry + side * Math.max(1, Math.floor(Math.abs(entry - stop) * r)) : null;
}

function withExits(setup: Setup, side: Side, { intent, open }: SetupFacts): Setup {
  if (intent === "exit") return { entry: setup.entry, stop: null, target: null };
  return intent === "add" ? withExitsOfPosition(setup, side, open) : setup;
}

/** New contracts leave together with those that are there, at the tightest stop and the nearest target. */
function withExitsOfPosition(byRule: Setup, side: Side, open: readonly Group[]): Setup {
  const pricesOf = (role: ExitRole): readonly number[] =>
    workingExits(open, role).flatMap(({ asked, price }) => {
      const aim = asked ?? price;
      return aim === null ? [] : [aim * side];
    });
  const [stops, targets] = [pricesOf("stop"), pricesOf("target")];
  const stop = stops.length === 0 ? byRule.stop : Math.max(...stops) * side;
  if (targets.length > 0) return { ...byRule, stop, target: Math.min(...targets) * side };
  // The trader wants no target where he has a stop and nothing else.
  return { ...byRule, stop, target: stops.length > 0 ? null : byRule.target };
}
