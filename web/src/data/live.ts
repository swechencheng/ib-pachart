/** Everything that is derived from the bars of the watched symbol, in one place and in the right order. */

import { computed, type ReadonlySignal, signal, type Signal } from "@preact/signals";
import { hours } from "../settings.ts";
import { Average, HigherAverage, type LineValues } from "./averages.ts";
import { BarStore } from "./bars.ts";
import { FrameBars } from "./frames.ts";
import { dayLevels, type Level } from "./levels.ts";
import { firstBar, type Hours, SessionIndex } from "./sessions.ts";
import { ShownBars } from "./shown.ts";
import type { Bar, BarSource } from "./types.ts";

export type Frame = "5m" | "15m" | "1h";

export interface LiveData {
  /** All hours. `net/session.ts` fills it, after it has set `sessions`. */
  readonly store: BarStore;
  readonly sessions: Signal<SessionIndex>;
  /** What the charts show, for the chosen hours. */
  readonly bars: Readonly<Record<Frame, BarSource>>;
  /** The EMA20 of each chart on its own bars. */
  readonly averages: Readonly<Record<Frame, LineValues>>;
  /** The EMA20 of the longer charts for the bars of the five-minute chart. */
  readonly higher: Readonly<Record<"15m" | "1h", LineValues>>;
  readonly levels: ReadonlySignal<readonly Level[]>;
  readonly lastBar: ReadonlySignal<Bar | null>;
}

const FRAME_SECONDS = { "15m": 900, "1h": 3600 } as const;

export function createLiveData(shownHours: ReadonlySignal<Hours>): LiveData {
  const store = new BarStore();
  const sessions = signal(SessionIndex.empty);
  const five = new ShownBars(store, () => sessions.peek(), shownHours);
  const joined = (seconds: number): FrameBars =>
    new FrameBars(five, (time) => {
      const session = sessions.peek().at(time);
      const base = session === null ? 0 : firstBar(session, shownHours.peek());
      return base + Math.floor((time - base) / seconds) * seconds;
    });
  const bars = { "5m": five, "15m": joined(FRAME_SECONDS["15m"]), "1h": joined(FRAME_SECONDS["1h"]) };
  const averages = {
    "5m": new Average(bars["5m"]),
    "15m": new Average(bars["15m"]),
    "1h": new Average(bars["1h"]),
  };
  const changes = signal(0);
  const count = (): void => {
    changes.value = changes.peek() + 1;
  };
  five.subscribe({ onReset: count, onBars: count });
  store.subscribe({ onReset: count, onBars: count });
  return {
    store,
    sessions,
    bars,
    averages,
    higher: {
      "15m": new HigherAverage(five, bars["15m"], averages["15m"]),
      "1h": new HigherAverage(five, bars["1h"], averages["1h"]),
    },
    levels: computed(() => {
      void changes.value;
      return dayLevels(five.bars, sessions.value, store.bars.at(-1)?.time ?? null);
    }),
    lastBar: computed(() => {
      void changes.value;
      return store.bars.at(-1) ?? null;
    }),
  };
}

/** The data of the page. */
export const live: LiveData = createLiveData(hours);
