/** What the card of the position says and why its keys are off. All of it follows from what is painted. */

import { computed } from "@preact/signals";
import { priceText, resultText } from "../format.ts";
import type { Group, InstrumentInfo, Position, Side, Trail } from "../protocol.ts";
import { closingObjection } from "../trade/closing.ts";
import { type ExitRole, workingExits } from "../trade/exits.ts";
import { resultAt } from "../trade/lines.ts";
import { breakEvenPrice, exitText, isProtected } from "./exits.ts";
import { positionName } from "./names.ts";
import { positionObstacle } from "./obstacles.ts";
import { painted } from "./painted.ts";
import { shownGroups, shownInstrument } from "./shown_contract.ts";

interface Facts {
  readonly position: Position;
  readonly instrument: InstrumentInfo;
  readonly groups: readonly Group[];
}

/** Null while nothing is open in the contract on the charts. */
const facts = computed<Facts | null>(() => {
  const [position, instrument] = [painted.position.value, shownInstrument.value];
  return position === null || instrument === null ? null : { position, instrument, groups: shownGroups.value };
});

/** A text that is empty without a position. */
const textOf = (read: (facts: Facts) => string) => computed(() => (facts.value === null ? "" : read(facts.value)));

export const isOpen = computed(() => facts.value !== null);
/** The same contract in another account is another position. */
export const identity = textOf(({ position: { contractId } }) => `${painted.trade.value?.account} ${contractId}`);
export const title = textOf(({ position, instrument }) => `${positionName(position.quantity)} at ${priceText(position.average, instrument)}`);

/** Trades against each other whose sum is no position: "Long 1, short 1". Otherwise empty. */
export const opposedWords = computed(() => {
  const openOn = (side: Side): number => shownGroups.value.reduce((sum, group) => sum + (group.side === side ? group.open : 0), 0);
  const [long, short] = [openOn(1), openOn(-1)];
  return isOpen.value || long === 0 || short === 0 ? "" : `${positionName(long)}, ${positionName(-short).toLowerCase()}`;
});

// --- what it brings -------------------------------------------------------------------------------------

/** Dollars at the last price, before commission. */
const result = computed<number | null>(() => {
  const [known, last] = [facts.value, painted.lastPrice.value];
  return known === null || last === null ? null : resultAt(known.position, last, known.instrument.tickValue);
});
export const resultWords = computed(() => (result.value === null ? "" : resultText(result.value)));
export const resultClass = computed(() => {
  const tone = result.value === null || result.value === 0 ? "" : result.value > 0 ? " gain" : " loss";
  return `position-result${tone}`;
});

const exitWords = (role: ExitRole) => textOf(({ position, groups, instrument }) => exitText(role, position, groups, instrument));
export const stopWords = exitWords("stop");
export const targetWords = exitWords("target");
export const isStopMissing = computed(() => facts.value !== null && !isProtected(facts.value.position, facts.value.groups));

/**
 * Other programs and orders by hand trade in the same account. At every fill the two differ for a moment, because the
 * account and the order tell of it one after the other: only the desk knows when that has lasted too long.
 */
export const accountWords = textOf(({ position: { symbol, atBroker, quantity } }) => {
  const isWarned = painted.trade.value?.alerts.some(({ kind, subject }) => kind === "mismatch" && subject === symbol) === true;
  if (!isWarned || atBroker === null || atBroker === quantity) return "";
  return `The account holds ${atBroker === 0 ? "nothing" : positionName(atBroker).toLowerCase()} in this contract.`;
});

// --- its keys -------------------------------------------------------------------------------------------

/** Contracts that "Close half" closes. */
export const half = computed(() => Math.floor(Math.abs(facts.value?.position.quantity ?? 0) / 2));
export const halfObstacle = computed(() => {
  const general = positionObstacle.value || closingObjection(shownGroups.value);
  return general || (half.value === 0 ? "There is only one contract." : "");
});
export const halfHint = textOf(({ position }) => `Closes ${half.value} of ${Math.abs(position.quantity)} contracts`);

const stops = computed(() => workingExits(shownGroups.value, "stop"));

export const breakEvenObstacle = computed(() => positionObstacle.value || (facts.value === null ? "" : objectionToBreakEven(facts.value)));
export const breakEvenHint = textOf(
  ({ position, instrument }) => `The ${stops.value.length > 1 ? "stops go" : "stop goes"} to ${priceText(breakEvenPrice(position), instrument)}.`,
);

function objectionToBreakEven({ position, instrument }: Facts): string {
  const [price, last] = [breakEvenPrice(position), painted.lastPrice.value];
  const isBeyond = (other: number): boolean => (other - price) * position.quantity > 0;
  if (stops.value.length === 0) return "There is no stop to move. Use Protect now.";
  if (stops.value.every(({ price: at, asked }) => !isLoose(asked ?? at, price, position))) {
    return `The stop is already at ${priceText(price, instrument)} or better.`;
  }
  return last === null || !isBeyond(last) ? `The market is not beyond ${priceText(price, instrument)} yet.` : "";
}

const isLoose = (stop: number | null, price: number, { quantity }: Position): boolean => stop === null || (price - stop) * quantity > 0;

/** How the stops of the open trades follow the market; null when they do not agree. */
export const trail = computed<Trail | null>(() => {
  const modes = new Set(shownGroups.value.filter(({ open }) => open > 0).map((group) => group.trail));
  const [mode] = modes;
  return modes.size === 1 ? (mode ?? null) : null;
});
