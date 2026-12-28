/** Both ways out of a range at once: a buy stop above and a sell stop below, each the protective stop of the other. */

import { computed, useSignalEffect } from "@preact/signals";
import type { JSX } from "preact";
import { live } from "../data/live.ts";
import { moneyText } from "../format.ts";
import { draftPair, type PairDraft } from "../state.ts";
import { enterPair } from "../trade/actions.ts";
import { riskOf } from "../trade/intent.ts";
import { CommandKey } from "./command_key.tsx";
import { objectionToPlan } from "./entry_obstacles.ts";
import { entryObstacle } from "./faces.ts";
import { Field } from "./field.tsx";
import { pairProblem } from "./inputs.ts";
import { painted, shownOnPanel } from "./painted.ts";
import type { Deed } from "./press.ts";
import { priceComplaint, readPrice, stepPrice, writePrice } from "./prices.ts";
import { useProposal } from "./proposal.ts";
import { shownGroups, shownInstrument } from "./shown_contract.ts";

const BARS_OF_AN_HOUR = 12;

const ends = {
  upper: computed(() => draftPair.value?.upper ?? null),
  lower: computed(() => draftPair.value?.lower ?? null),
} as const;

const hasPosition = computed(() => painted.position.value !== null);

/** Why there can be no breakout now, whatever its prices are. */
const barrier = computed<string>(() => {
  if (hasPosition.value) return "Only possible without a position.";
  const isWaiting = shownGroups.value.some(({ legs }) => legs.some(({ role }) => role === "entry"));
  const isArmed = painted.trade.value?.armed.some(({ symbol }) => symbol === painted.market.value?.symbol) === true;
  return isWaiting || isArmed ? "Only possible while no other entry waits." : "";
});
const isBarred = computed(() => barrier.value !== "");

const isReversed = computed(() => {
  const pair = painted.draftPair.value;
  return pair !== null && pair.upper < pair.lower;
});

const objection = computed<string>(() => {
  const [pair, last] = [painted.draftPair.value, painted.lastPrice.value];
  if (barrier.value !== "") return barrier.value;
  if (painted.pairProblem.value !== "") return painted.pairProblem.value;
  if (pair === null) return "Choose two prices first.";
  if (pair.upper === pair.lower) return "The two prices must differ.";
  if (isReversed.value) return "The upper price is below the lower one.";
  const isInside = last === null || (pair.lower < last && last < pair.upper);
  if (!isInside) return "The market has already left this range.";
  // For the limit the larger side of a symbol counts, and with a position in an older contract that can be either one.
  const plan = { intent: "open", quantity: painted.quantity.value } as const;
  return objectionToPlan({ ...plan, side: 1 }) || objectionToPlan({ ...plan, side: -1 });
});

const hint = computed<string>(() => {
  const [pair, instrument] = [painted.draftPair.value, shownInstrument.value];
  if (objection.value !== "" || pair === null || instrument === null) return objection.value;
  return `Risk ${moneyText(riskOf(pair.upper, pair.lower, painted.quantity.value, instrument.tickValue))} on either side`;
});

/** Two prices in the wrong order can be swapped at any time. */
const obstacle = computed<string>(() => {
  if (isReversed.value) return painted.pairProblem.value;
  return entryObstacle.value || objection.value;
});
const name = computed(() => (isReversed.value ? "Swap" : "Set both"));
/** In another symbol the same words set another range. */
const meaning = computed(() => `${name.value} ${painted.market.value?.symbol}`);

/** With a position it is not possible, and on a laptop its rows would push the keys of that below the edge. */
export function Breakout(): JSX.Element | null {
  useProposal(
    () => (isBarred.value ? undefined : (draftPair.value ??= lastHour())),
    () => (draftPair.value = null),
  );
  // A trade has begun: the lines of the range would only be in the way.
  useSignalEffect(() => {
    if (isBarred.value) draftPair.value = null;
  });
  if (hasPosition.value) return null;
  return (
    <>
      <span>Breakout</span>
      <div class="field-pair">
        <End label="Upper price" end="upper" />
        <End label="Lower price" end="lower" />
      </div>
      <div class="breakout-line">
        <p class="ticket-hint">{hint}</p>
        <CommandKey class="plain-key breakout-key" obstacle={obstacle.value} meaning={meaning.value} read={deed}>
          {name}
        </CommandKey>
      </div>
    </>
  );
}

function End({ label, end }: { readonly label: string; readonly end: keyof PairDraft }): JSX.Element {
  return (
    <Field
      label={label}
      counts="at once"
      value={ends[end]}
      isOff={isBarred.value}
      write={writePrice}
      read={readPrice}
      step={stepPrice}
      apply={(price) => (draftPair.value = { ...(draftPair.peek() ?? lastHour() ?? { upper: price, lower: price }), [end]: price })}
      start={() => lastHour()?.[end] ?? null}
      onWrong={(isWrong) => (pairProblem.value = isWrong ? priceComplaint() : "")}
    />
  );
}

/** One tick beyond the bars of the last hour on the chart. */
function lastHour(): PairDraft | null {
  const bars = live.bars["5m"].bars.slice(-BARS_OF_AN_HOUR);
  if (bars.length === 0) return null;
  return { upper: Math.max(...bars.map(({ high }) => high)) + 1, lower: Math.min(...bars.map(({ low }) => low)) - 1 };
}

function deed(): Deed | null {
  const pair = painted.draftPair.peek();
  if (pair === null) return null;
  const { upper, lower } = pair;
  if (isReversed.peek()) return async () => void (draftPair.value = { upper: lower, lower: upper });
  const shown = shownOnPanel();
  return async () => {
    // The lines of the orders take the place of the drafts, unless the trader has moved on.
    if ((await enterPair(upper, lower, shown)) && draftPair.peek() === pair) draftPair.value = null;
  };
}
