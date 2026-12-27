/**
 * What is on the screen. Messages change the state of the page at any moment, the screen changes only with a frame.
 * So everything on the panel is made of these copies, which are renewed once per frame, right before it is painted:
 * a press that reads them finds what the trader had before his eyes, never a price that has arrived but is not
 * painted yet.
 */

import { batch, computed, effect, type ReadonlySignal, signal } from "@preact/signals";
import { indexAt } from "../data/bars.ts";
import { live } from "../data/live.ts";
import type { Bar } from "../data/types.ts";
import { exitObstacle, linkObstacle, obstacle } from "../orders/readiness.ts";
import type { SignalBar } from "../protocol.ts";
import { isReversing } from "../settings.ts";
import { ask, bid, connection, draftPair, draftPrice, lastPrice, market, pad, position, trade } from "../state.ts";
import { quantityNow, type Shown } from "../trade/actions.ts";
import { ruleNow } from "../trade/rule.ts";
import { distanceProblem, pairProblem, priceProblem, quantityProblem } from "./inputs.ts";

/** The bars behind the prices of the signal pad. */
export interface PadBars {
  readonly final: Bar | null;
  readonly running: Bar | null;
}

const padBars = computed<PadBars>(() => {
  void live.lastBar.value; // the bars themselves are no signal
  return { final: barOf(pad.value?.now), running: barOf(pad.value?.close) };
});

function barOf(entry: SignalBar | null | undefined): Bar | null {
  if (entry === null || entry === undefined) return null;
  const { bars } = live.store;
  const bar = bars[indexAt(bars, entry.time)];
  return bar?.time === entry.time ? bar : null;
}

interface Copy {
  readonly source: ReadonlySignal<unknown>;
  readonly renew: () => void;
}

let copies: readonly Copy[] = [];

function copyOf<T>(source: ReadonlySignal<T>): ReadonlySignal<T> {
  const copy = signal(source.peek());
  copies = [...copies, { source, renew: () => (copy.value = source.peek()) }];
  return copy;
}

export const painted = {
  isConnected: copyOf(computed(() => connection.value === "live")),
  /** Why nothing can be changed, why no order can be sent that only ends the position, and why no new trade can be begun. */
  linkObstacle: copyOf(linkObstacle),
  exitObstacle: copyOf(exitObstacle),
  obstacle: copyOf(obstacle),
  /** What is wrong with a number that every entry uses. */
  inputProblem: copyOf(computed(() => quantityProblem.value || distanceProblem.value)),
  priceProblem: copyOf(priceProblem),
  pairProblem: copyOf(pairProblem),
  trade: copyOf(trade),
  market: copyOf(market),
  position: copyOf(position),
  pad: copyOf(pad),
  bars: copyOf(padBars),
  lastPrice: copyOf(lastPrice),
  bid: copyOf(bid),
  ask: copyOf(ask),
  /** Contracts of the next entry. */
  quantity: copyOf(computed(quantityNow)),
  rule: copyOf(computed(ruleNow)),
  isReversing: copyOf(isReversing),
  draftPrice: copyOf(draftPrice),
  draftPair: copyOf(draftPair),
} as const;

/** Renews the copies at once, and then with the next frame whenever something has changed. Returns the function that ends it. */
export function paintWithFrames(): () => void {
  let frame: number | null = null;
  const renew = (): void => {
    frame = null;
    batch(() => {
      for (const copy of copies) copy.renew();
    });
  };
  renew();
  const stopListening = effect(() => {
    for (const { source } of copies) void source.value;
    frame ??= requestAnimationFrame(renew);
  });
  return () => {
    stopListening();
    if (frame !== null) cancelAnimationFrame(frame);
  };
}

/** What an entry is made of, as the panel shows it. */
export function shownOnPanel(): Shown {
  return {
    market: painted.market.peek(),
    position: painted.position.peek(),
    pad: painted.pad.peek(),
    quantity: painted.quantity.peek(),
    rule: painted.rule.peek(),
    isReversing: painted.isReversing.peek(),
  };
}
