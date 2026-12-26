/** What each key of the entries says and whether it is on. All of it follows from what is painted. */

import { computed, type ReadonlySignal } from "@preact/signals";
import { moneyText, priceText } from "../format.ts";
import type { Armed, Side } from "../protocol.ts";
import type { Preview } from "../state.ts";
import { type Intent, intentOf, orderTypeAt } from "../trade/intent.ts";
import { armedName, entryName, type Way } from "./names.ts";
import { painted } from "./painted.ts";
import { riskOfSetup, type Setup, setupOf } from "./setups.ts";
import { isClosing, shownGroups, shownInstrument } from "./shown_contract.ts";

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
const CLOSING = "The position is being closed.";
/** From here on cents only take room. */
const LARGE_RISK = 100;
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

/** The sentence that stands between the signal pad and the ticket. */
export const reason = computed<string>(() => {
  const isBarMissing = painted.pad.value !== null && painted.pad.value.close === null;
  return entryObstacle.value || (isBarMissing ? objectionTo("close", "close", "open", null) : "");
});

function createFace(kind: KeyKind, side: Side): Face {
  const armed = computed(() => (kind === "close" ? armedOn(side) : NONE));
  const intent = computed(() => intentOf(side, painted.position.value?.quantity ?? 0, painted.isReversing.value));
  const way = computed<Way>(() => (kind === "price" ? wayToPrice(side) : kind));
  const setup = computed(() => {
    const newest = armed.value.at(-1);
    return newest === undefined ? setupNow(way.value, side, intent.value) : armedSetup(newest);
  });
  const objection = computed(() => objectionTo(kind, way.value, intent.value, setup.value));
  const obstacle = computed(() => {
    if (armed.value.length > 0) return painted.isConnected.value ? "" : painted.obstacle.value;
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

function setupNow(way: Way, side: Side, intent: Intent): Setup | null {
  return setupOf(way, side, {
    pad: painted.pad.value,
    bid: painted.bid.value,
    ask: painted.ask.value,
    price: painted.draftPrice.value,
    rule: painted.rule.value,
    intent,
    open: shownGroups.value,
  });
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

/** When its bar has just ended, an armed entry still belongs to that bar and not to the next one. */
function armedSetup({ side, bar }: Armed): Setup | null {
  const pad = painted.pad.value;
  const entry = pad?.now?.time === bar ? pad.now : (pad?.close ?? null);
  if (entry === null) return null;
  const [price, stop, target] = side === 1 ? entry.buy : entry.sell;
  return { entry: price, stop, target };
}

function riskText(setup: Setup | null, side: Side): string {
  const instrument = shownInstrument.value;
  if (setup === null || instrument === null) return "";
  const risk = riskOfSetup(setup, side, painted.quantity.value, instrument.tickValue);
  if (risk === null) return "";
  return risk < LARGE_RISK ? moneyText(risk) : `$${Math.round(risk)}`;
}

// --- why a key is off -----------------------------------------------------------------------------------

/** What keeps every entry of this kind away. Neither the limits of the day nor the ticket may bar the way out. */
function commonObstacle(intent: Intent): string {
  const general = painted.obstacle.value;
  const closing = isClosing.value ? CLOSING : "";
  if (intent !== "exit") return general || closing || painted.inputProblem.value;
  const isOnlyLimit = general === painted.trade.value?.day.blocked;
  return (isOnlyLimit ? "" : general) || closing;
}

function objectionTo(kind: KeyKind, way: Way, intent: Intent, setup: Setup | null): string {
  if (kind === "price" && painted.priceProblem.value !== "") return painted.priceProblem.value;
  const isAgainstPosition = intent === "exit" || intent === "reverse";
  if (way === "limit" && isAgainstPosition) return "To take profit there, move the target.";
  if (setup !== null) return "";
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
