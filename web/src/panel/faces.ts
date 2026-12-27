/** What each key of the entries says and whether it is on. All of it follows from what is painted. */

import { computed, type ReadonlySignal } from "@preact/signals";
import type { Armed, Side } from "../protocol.ts";
import type { Preview } from "../state.ts";
import { type Intent, intentOf, orderTypeAt } from "../trade/intent.ts";
import { shortMoney } from "./amounts.ts";
import { commonObstacle, objectionTo, reversalObstacle } from "./entry_obstacles.ts";
import { armedName, entryName, type KeyKind, type Way } from "./names.ts";
import { isDayOver, serverObstacle } from "./obstacles.ts";
import { painted } from "./painted.ts";
import { passedBy, riskOfSetup, type Setup, type SetupFacts, setupOf, setupOfArmed } from "./setups.ts";
import { shownGroups, shownInstrument, shownPrice } from "./shown_contract.ts";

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

/** Why some keys are off while others are on. What keeps a key at the market off concerns all entries of its side, so that is told first. */
const singleReason = computed<string>(() => {
  const wayOut: Side = (painted.position.value?.quantity ?? 0) > 0 ? -1 : 1;
  const wayIn: Side = wayOut === 1 ? -1 : 1;
  const faces = [FACES.market, FACES.now, FACES.close].flatMap((face) => [face[wayOut], face[wayIn]]);
  const single = faces.find(({ obstacle, objection }) => objection.value !== "" && obstacle.value === objection.value);
  return single?.objection.value ?? "";
});

/** It comes and goes with the price, several times an hour: that is nothing to warn of. */
export const isReasonMinor = computed(() => (entryObstacle.value === "" || isDayOver.value) && singleReason.value !== "");

/** The sentence that stands between the signal pad and the ticket. */
export const reason = computed<string>(() => {
  if (isReasonMinor.value) return singleReason.value;
  return isDayOver.value ? "No more entries today." : entryObstacle.value; // the foot of the panel says why the day is over
});

/** What turning the position around at the market opens, whatever the ticket says about opposite entries. */
export const reversalPreview = computed<Preview | null>(() => {
  const side = (painted.position.value?.quantity ?? 0) > 0 ? -1 : 1;
  const setup = reversalObstacle.value === "" ? setupOf("market", side, factsFor("reverse")) : null;
  return setup && { side, ...setup, quantity: painted.quantity.value, isReversing: true };
});

function createFace(kind: KeyKind, side: Side): Face {
  const armed = computed(() => (kind === "close" ? armedOn(side) : NONE));
  const newest = computed(() => armed.value.at(-1));
  const way = computed<Way>(() => (kind === "price" ? wayToPrice(side) : kind));
  const intentWith = (isReversing: boolean): Intent =>
    intentOf(side, painted.position.value?.quantity ?? 0, isReversing, way.value === "limit");
  const intent = computed(() => intentWith(painted.isReversing.value));
  const setup = computed(() => {
    const entry = newest.value;
    return entry === undefined ? setupOf(way.value, side, factsFor(intent.value)) : setupOfArmed(entry, factsFor(intentWith(entry.reverse)));
  });
  /** Where it gets in, and what it can lose from there. The key shows the price of the order. */
  const filled = computed(() => {
    if (setup.value === null || way.value !== "now") return setup.value;
    return passedBy(side === 1 ? painted.ask.value : painted.bid.value, setup.value, side);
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
      if (newest.value !== undefined) return armedName(side, newest.value.quantity, painted.quantity.value);
      return entryName(way.value, side, intent.value);
    }),
    price: computed(() => shownPrice(setup.value?.entry ?? null)),
    risk: computed(() => (armed.value.length > 0 ? "Cancel" : riskText(filled.value, side))),
    preview: computed(() => {
      if (obstacle.value !== "" || filled.value === null) return null;
      const { quantity, reverse } = newest.value ?? { quantity: painted.quantity.value, reverse: painted.isReversing.value };
      return { side, ...filled.value, quantity, isReversing: reverse && intent.value !== "target" };
    }),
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
