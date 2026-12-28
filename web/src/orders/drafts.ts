/** The prices the trader is choosing for an order, as rows. The panel shows the same signals in its fields. */

import { batch, computed, type ReadonlySignal } from "@preact/signals";
import { isPriceTicketOpen, isReversing } from "../settings.ts";
import { draftPair, draftPrice, lastPrice, market, type PairDraft, position } from "../state.ts";
import { enterAt, enterPair, quantityNow, type Shown } from "../trade/actions.ts";
import { ruleNow } from "../trade/rule.ts";
import type { Busy } from "./busy.ts";
import { draftRow, pairRows } from "./draft_rows.ts";
import { buyOffer, objectionToPlan, sellOffer, shownGroups } from "./offers.ts";
import { obstacle } from "./readiness.ts";
import type { Grip, Row } from "./rows.ts";

const DRAFT = "draft";
const PAIR = "pair";

const isEntryWaiting = computed(() => shownGroups.value.some(({ legs }) => legs.some(({ role }) => role === "entry")));

const pairObstacle = computed<string>(() => {
  const [pair, last] = [draftPair.value, lastPrice.value];
  if (obstacle.value !== "") return obstacle.value;
  if (position.value !== null) return "Only possible without a position.";
  if (isEntryWaiting.value) return "Only possible while no other entry waits.";
  if (pair === null) return "";
  if (pair.upper <= pair.lower) return "The upper price must be above the lower one.";
  const isInside = last === null || (pair.lower < last && last < pair.upper);
  if (!isInside) return "The market has already left this range.";
  // For the limit the larger side of a symbol counts, and with a position in an older contract that can be either one.
  const plan = { intent: "open", quantity: quantityNow() } as const;
  return objectionToPlan({ ...plan, side: 1 }) || objectionToPlan({ ...plan, side: -1 });
});

/** What an entry is made of, as the row shows it: the key that is pressed means this and not what came after it. */
const shown = computed<Shown>(() => ({
  market: market.value,
  position: position.value,
  pad: null,
  quantity: quantityNow(),
  rule: ruleNow(),
  isReversing: isReversing.value,
}));

/** Starts an order at this price: the trader goes on with the line on the chart or with the ticket of the panel. */
export function choosePrice(price: number): void {
  draftPrice.value = price;
  isPriceTicketOpen.value = true;
}

/** Takes the prices the trader was choosing off the chart. Returns whether there were any. */
export function dropDrafts(): boolean {
  const hadSome = draftPrice.peek() !== null || draftPair.peek() !== null;
  batch(() => {
    draftPrice.value = null;
    draftPair.value = null;
  });
  return hadSome;
}

export function createDrafts(busy: Busy): ReadonlySignal<readonly Row[]> {
  const single = computed(() => {
    const [price, grid] = [draftPrice.value, market.value?.instrument];
    if (price === null || grid === undefined) return [];
    const facts = shown.value;
    const row = draftRow(price, {
      grid,
      quantity: facts.quantity,
      isBusy: busy.has(DRAFT),
      buy: buyOffer.value,
      sell: sellOffer.value,
      enter: (side, type, at) => void enterDraft(busy, at, () => enterAt(side, type, at, facts)),
      remove: () => void (draftPrice.value = null),
      grip: priceGrip(price),
    });
    return [row];
  });
  const both = computed(() => {
    const [pair, grid] = [draftPair.value, market.value?.instrument];
    if (pair === null || grid === undefined) return [];
    const facts = shown.value;
    return pairRows(pair, {
      grid,
      tickValue: grid.tickValue,
      quantity: facts.quantity,
      obstacle: pairObstacle.value,
      isBusy: busy.has(PAIR),
      enter: (upper, lower) => void enterBoth(busy, pair, () => enterPair(upper, lower, facts)),
      remove: () => void (draftPair.value = null),
      upperGrip: pairGrip(pair, "upper"),
      lowerGrip: pairGrip(pair, "lower"),
    });
  });
  return computed(() => [...single.value, ...both.value]);
}

/** The order's own line takes the place of the draft, unless the trader has moved on to another price. */
async function enterDraft(busy: Busy, price: number, command: () => Promise<boolean>): Promise<void> {
  if ((await busy.run([DRAFT], command)) && draftPrice.peek() === price) draftPrice.value = null;
}

async function enterBoth(busy: Busy, pair: PairDraft, command: () => Promise<boolean>): Promise<void> {
  if ((await busy.run([PAIR], command)) && draftPair.peek() === pair) draftPair.value = null;
}

/** `before` is the price at the beginning of the drag. What has been removed meanwhile stays away. */
function priceGrip(before: number): Grip {
  const move = (price: number): void => {
    if (draftPrice.peek() !== null) draftPrice.value = price;
  };
  return { move, drop: () => undefined, cancel: () => move(before) };
}

function pairGrip(before: PairDraft, end: keyof PairDraft): Grip {
  const move = (price: number): void => {
    const pair = draftPair.peek();
    if (pair === null) return;
    const limited = end === "upper" ? Math.max(price, pair.lower + 1) : Math.min(price, pair.upper - 1);
    draftPair.value = { ...pair, [end]: limited };
  };
  return { move, drop: () => undefined, cancel: () => move(before[end]) };
}
