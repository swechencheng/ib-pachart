/** The result of the day, always the last line of the panel. What was filled folds out above it, so the line keeps its place. */

import { computed, useSignal } from "@preact/signals";
import type { JSX } from "preact";
import { live } from "../data/live.ts";
import { moneyText, priceText, resultText, timeText } from "../format.ts";
import type { Day, Fill, Trade } from "../protocol.ts";
import { painted } from "./painted.ts";
import { instrumentOf } from "./shown_contract.ts";

const ROLES: Readonly<Record<Fill["role"], string>> = { entry: "entry", stop: "stop", target: "target", exit: "close" };

const day = computed<Day | null>(() => painted.trade.value?.day ?? null);
const fillsToday = computed<readonly Fill[]>(() => (painted.trade.value === null ? [] : fillsOfDay(painted.trade.value)));

export function DayLine(): JSX.Element | null {
  const isOpen = useSignal(false);
  if (day.value === null) return null;
  const { realized, commission, isLifted } = day.value;
  const tone = realized === 0 ? "" : realized > 0 ? " gain" : " loss";
  return (
    <section class="day" aria-label="Today">
      {isOpen.value && <Fills />}
      {isLifted && <p class="day-note">You have lifted today's limits.</p>}
      <div class="day-line">
        <button type="button" class="fold-key" aria-expanded={isOpen.value} onClick={() => (isOpen.value = !isOpen.value)}>
          {wordsOf(day.value, fillsToday.value.length > 0)}
        </button>
        <b class={`day-result${tone}`} title={`After ${moneyText(commission)} of commission`}>
          {resultText(realized)}
        </b>
      </div>
    </section>
  );
}

/** A trade counts when all of it has been closed. The dollars count its commission from the first fill, and every contract that is closed. */
function wordsOf({ trades, losers }: Day, hasFills: boolean): string {
  if (trades === 0) return hasFills ? "Today, no trade finished yet" : "Today, no trades yet";
  return `Today, ${trades} ${trades === 1 ? "trade" : "trades"}${losers === 0 ? "" : `, ${losers} lost`}`;
}

function Fills(): JSX.Element {
  return (
    <div class="fills">
      {fillsToday.value.length === 0 && "Nothing has been filled today."}
      {fillsToday.value.map((fill) => (
        <FillRow key={fill.id} {...fill} />
      ))}
    </div>
  );
}

function FillRow({ time, side, quantity, symbol, price, role }: Fill): JSX.Element {
  const instrument = instrumentOf(symbol);
  return (
    <div class="fill-row">
      <span>{timeText(time)}</span>
      <span>
        {side === 1 ? "Bought" : "Sold"} {quantity} {symbol}
      </span>
      <span>{instrument === null ? "–" : priceText(price, instrument)}</span>
      <span>{ROLES[role]}</span>
    </div>
  );
}

/** The newest first. The server also sends those of the day before, for the marks on the chart. */
function fillsOfDay({ fills, day: { date } }: Trade): readonly Fill[] {
  const session = live.sessions.value.all.find((item) => item.date === date);
  const isToday = ({ time }: Fill): boolean => session === undefined || (session.open <= time && time < session.close);
  return fills.filter(isToday).toReversed();
}
