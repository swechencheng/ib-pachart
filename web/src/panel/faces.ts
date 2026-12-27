/** What each key of the entries says and whether it is on. All of it follows from what is painted. */

import { computed, type ReadonlySignal } from "@preact/signals";
import { priceText } from "../format.ts";
import { CLOSING } from "../orders/objection.ts";
import type { Armed, Side } from "../protocol.ts";
import type { Preview } from "../state.ts";
import { excessOf, type Intent, intentOf, orderTypeAt } from "../trade/intent.ts";
import { shortMoney } from "./amounts.ts";
import { aimsOf } from "./exits.ts";
import { armedName, entryName, type Way } from "./names.ts";
import { isDayOver, newTradeObstacle, serverObstacle } from "./obstacles.ts";
import { painted } from "./painted.ts";
import { riskOfSetup, type Setup, type SetupFacts, setupOf, setupOfArmed } from "./setups.ts";
import { contractsOn, isClosing, shownGroups, shownInstrument } from "./shown_contract.ts";

/** Behind the last bar, behind the running one, at the market, or at the price in the ticket. */
export type KeyKind = "now" | "close" | "market" | "price";

export interface Face {
  readonly name: ReadonlySignal<string>;
  readonly price: ReadonlySignal<string>;
  /** "$23.75"; "Cancel" on an armed entry; empty when the key opens nothing. */
  readonly risk: ReadonlySignal<string>;
  /** Why the key is off, as a sentence; empty when it is on. */
  readonly obstacle: ReadonlySignal<string>;
  /** The part of it that concerns this key alone. */
  readonly objection: ReadonlySignal<string>;
  readonly preview: ReadonlySignal<Preview | null>;
  /** An order at a price is a stop or a limit, depending on where the market is. */
  readonly way: ReadonlySignal<Way>;
  /** The entries of this side that wait for the close of the bar. While there are any, the key takes them back. */
  readonly armed: ReadonlySignal<readonly Armed[]>;
}

const NOTHING = "–";
const NONE: readonly Armed[] = [];

const FACES: Readonly<Record<KeyKind, Readonly<Record<Side, Face>>>> = {
  now: { 1: createFace("now", 1), [-1]: createFace("now", -1) },
  close: { 1: createFace("close", 1), [-1]: createFace("close", -1) },
  market: { 1: createFace("market", 1), [-1]: createFace("market", -1) },
  price: { 1: createFace("price", 1), [-1]: createFace("price", -1) },
};

export function faceOf(kind: KeyKind, side: Side): Face {
  return FACES[kind][side];
}

/** What keeps every new trade away; empty when nothing does. */
export const entryObstacle = computed<string>(() => commonObstacle("open"));

/** Why one key of the signal pad is off while others are on. */
const singleReason = computed<string>(() => {
  const wayOut: Side = (painted.position.value?.quantity ?? 0) > 0 ? -1 : 1;
  const wayIn: Side = wayOut === 1 ? -1 : 1;
  const pad = [FACES.now[wayOut], FACES.now[wayIn], FACES.close[wayOut], FACES.close[wayIn]];
  const single = pad.find(({ obstacle, objection }) => objection.value !== "" && obstacle.value === objection.value);
  return single?.objection.value ?? "";
});

/** The sentence that stands between the signal pad and the ticket. */
export const reason = computed<string>(() => {
  if (singleReason.value !== "") return singleReason.value;
  return isDayOver.value ? "No more entries today." : entryObstacle.value; // the foot of the panel says why the day is over
});

/** It comes and goes with the price, several times an hour: that is nothing to warn of. */
export const isReasonMinor = computed(() => singleReason.value !== "");

function createFace(kind: KeyKind, side: Side): Face {
  const armed = computed(() => (kind === "close" ? armedOn(side) : NONE));
  const intentWith = (isReversing: boolean): Intent => intentOf(side, painted.position.value?.quantity ?? 0, isReversing);
  const intent = computed(() => intentWith(painted.isReversing.value));
  const way = computed<Way>(() => (kind === "price" ? wayToPrice(side) : kind));
  const setup = computed(() => {
    const newest = armed.value.at(-1);
    return newest === undefined ? setupOf(way.value, side, factsFor(intent.value)) : setupOfArmed(newest, factsFor(intentWith(newest.reverse)));
  });
  const objection = computed(() => objectionTo(kind, way.value, side, intent.value, setup.value));
  const obstacle = computed(() => {
    if (armed.value.length > 0) return serverObstacle.value;
    return commonObstacle(intent.value) || objection.value;
  });
  return {
    armed,
    way,
    objection,
    obstacle,
    name: computed(() => {
      const newest = armed.value.at(-1);
      if (newest !== undefined) return armedName(side, newest.quantity, painted.quantity.value);
      return entryName(way.value, side, intent.value);
    }),
    price: computed(() => {
      const instrument = shownInstrument.value;
      return setup.value === null || instrument === null ? NOTHING : priceText(setup.value.entry, instrument);
    }),
    risk: computed(() => (armed.value.length > 0 ? "Cancel" : riskText(setup.value, side))),
    preview: computed(() => (obstacle.value !== "" || setup.value === null ? null : { side, ...setup.value })),
  };
}

// --- prices ---------------------------------------------------------------------------------------------

function factsFor(intent: Intent): SetupFacts {
  return {
    pad: painted.pad.value,
    last: painted.lastPrice.value,
    bid: painted.bid.value,
    ask: painted.ask.value,
    price: painted.draftPrice.value,
    rule: painted.rule.value,
    intent,
    open: shownGroups.value,
  };
}

function wayToPrice(side: Side): Way {
  const [price, last] = [painted.draftPrice.value, painted.lastPrice.value];
  if (price === null || last === null) return side === 1 ? "limit" : "stop";
  return orderTypeAt(side, price, last) === "STP" ? "stop" : "limit";
}

function armedOn(side: Side): readonly Armed[] {
  const symbol = painted.market.value?.symbol;
  const all = painted.trade.value?.armed.filter((entry) => entry.symbol === symbol && entry.side === side) ?? NONE;
  return all.length === 0 ? NONE : all;
}

function riskText(setup: Setup | null, side: Side): string {
  const instrument = shownInstrument.value;
  if (setup === null || instrument === null) return "";
  const risk = riskOfSetup(setup, side, painted.quantity.value, instrument.tickValue);
  return risk === null ? "" : shortMoney(risk);
}

// --- why a key is off -----------------------------------------------------------------------------------

/** What keeps every entry of this kind away. Neither the limits of the day nor the ticket may bar the way out. */
function commonObstacle(intent: Intent): string {
  const closing = isClosing.value ? CLOSING : "";
  if (intent === "exit") return painted.exitObstacle.value || closing;
  return newTradeObstacle.value || closing || painted.inputProblem.value;
}

function objectionTo(kind: KeyKind, way: Way, side: Side, intent: Intent, setup: Setup | null): string {
  if (kind === "price" && painted.priceProblem.value !== "") return painted.priceProblem.value;
  if (way === "limit" && isAgainstPosition(intent)) return "To take profit there, move the target.";
  const [total, most] = [contractsOn(side) + painted.quantity.value, painted.trade.value?.limits.maxContracts ?? Infinity];
  if (intent !== "exit" && total > most) return `That would be ${total} contracts, the limit is ${most}.`;
  if (setup !== null) {
    const hasPrice = kind === "now" || kind === "price";
    return hasPrice ? objectionToPlace(way, side, intent, setup.entry) || objectionToExits(side, intent, setup) : "";
  }
  switch (kind) {
    case "now":
      return "There is no finished bar yet.";
    case "close":
      return "The next bar has no trade yet.";
    case "market":
      return "There is no quote right now.";
    case "price":
      return "Choose a price first.";
  }
}

function isAgainstPosition(intent: Intent): boolean {
  return intent === "exit" || intent === "reverse";
}

/** The market moves on while a key shows its price. An entry may follow it for some ticks, the stop of a position may not. */
function objectionToPlace(way: Way, side: Side, intent: Intent, price: number): string {
  const [instrument, limits] = [shownInstrument.value, painted.trade.value?.limits];
  const type = way === "limit" ? "LMT" : "STP";
  const market = type === "STP" ? painted.lastPrice.value : side === 1 ? painted.ask.value : painted.bid.value;
  if (market === null || instrument === null || limits === undefined) return "";
  const excess = excessOf(type, side, price, market);
  const place = `${market === price ? "at" : market > price ? "above" : "below"} ${priceText(price, instrument)}`;
  if (isAgainstPosition(intent)) return excess < 0 ? "" : `The market is already ${place}.`;
  if (excess <= limits.maxChaseTicks) return "";
  const distance = priceText(excess, instrument);
  return type === "STP" ? `The market is already ${distance} ${place}.` : `The limit lies ${distance} beyond the market.`;
}

/** What the position has on the way to this price takes effect before the order would. */
function objectionToExits(side: Side, intent: Intent, { entry, stop, target }: Setup): string {
  if (stop !== null && (entry - stop) * side <= 0) return `The stop at ${textOf(stop)} comes first.`;
  if (target !== null && (target - entry) * side <= 0) return `The target at ${textOf(target)} comes first.`;
  if (!isAgainstPosition(intent)) return "";
  // Below zero a stop is nearer to the market than this price, and above zero it is further away.
  const groups = shownGroups.value.filter(({ open }) => open > 0);
  const places = aimsOf(groups, "stop").map((aim) => (aim - entry) * side);
  if (intent === "reverse") {
    const nearest = Math.min(...places);
    return nearest < 0 ? `The stop at ${textOf(entry + nearest * side)} comes first.` : "";
  }
  const [farthest, isBare] = [Math.max(...places), groups.some((group) => aimsOf([group], "stop").length === 0)];
  return isBare || places.length === 0 || farthest > 0 ? "" : `The stop is already at ${textOf(entry + farthest * side)}.`;
}

function textOf(price: number): string {
  const instrument = shownInstrument.value;
  return instrument === null ? NOTHING : priceText(price, instrument);
}
