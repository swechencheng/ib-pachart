/** The whole page behind a chart: a market with bars, its calendar and an element for the chart. */

import { live } from "../../src/data/live.ts";
import { SessionIndex } from "../../src/data/sessions.ts";
import type { Bar } from "../../src/data/types.ts";
import type { InstrumentInfo, SessionRow } from "../../src/protocol.ts";
import { hours, isBarCountShown, shownLevels } from "../../src/settings.ts";
import { market, status } from "../../src/state.ts";
import { LEVEL_NAMES, type LevelName } from "../../src/data/levels.ts";
import { closes } from "../data/build.ts";
import { CONTRACT, MES, openPage } from "../fake_page.ts";
import { at, prices } from "./scene.ts";
import { openStage, type Stage, type Stroke } from "./stage.ts";

/** Sessions of 23 hours; the regular hours are the bars 186 to 266 of each. */
const DAY = 288;
export const REGULAR = 186;
const session = (index: number): SessionRow => {
  const first = index * DAY;
  return [`day ${index}`, at(first), at(first + 276), at(first + REGULAR), at(first + 267)];
};
export const SESSIONS = Array.from({ length: 14 }, (_, index) => session(index));

/** All bars from the first session up to `last`, in the slots in which the market is open. */
export function barsUntil(last: number): readonly Bar[] {
  return closes(at(0), prices(last + 1)).filter((_, index) => index % DAY < 276);
}

export interface Page extends Stage {
  /** As many frames as it takes until everything has arrived. */
  settle(): readonly Stroke[];
  /** A change of the newest bar. */
  trade(close: number): void;
}

/** Three sessions; the newest bar is the tenth of the regular hours. The market is closed, so that nothing counts. */
export function openChartPage(last = 3 * DAY + REGULAR + 9): Page {
  const stage = openStage();
  stage.calm(true);
  openPage();
  hours.value = "all";
  isBarCountShown.value = true;
  shownLevels.value = Object.fromEntries(LEVEL_NAMES.map((name) => [name, true])) as Record<LevelName, boolean>;
  openMarket(false);
  live.sessions.value = new SessionIndex(SESSIONS);
  live.store.reset(barsUntil(last), false);
  return {
    ...stage,
    settle() {
      const strokes: Stroke[] = [];
      for (let index = 0; index < 20; index += 1) strokes.push(...stage.frame());
      return strokes;
    },
    trade(close) {
      const bar = live.store.bars.at(-1);
      if (bar === undefined) throw new Error("no bar");
      live.store.put([{ ...bar, high: Math.max(bar.high, close), low: Math.min(bar.low, close), close }]);
    },
  };
}

/** What the server says about the hours counts until the end of the test. */
export function openMarket(isOpen: boolean): void {
  const until = Number.MAX_SAFE_INTEGER;
  status.value = { t: "status", feed: "ready", reason: "", markets: { MES: { isOpen, until, isStale: false } } };
}

/** Another symbol, or the same one with another contract. */
export function watch(instrument: Partial<InstrumentInfo>, contract: string, bars: readonly Bar[]): void {
  market.value = { symbol: "MES", instrument: { ...MES, ...instrument }, contract: { ...CONTRACT, name: contract }, roll: null };
  live.store.reset(bars, false);
}
