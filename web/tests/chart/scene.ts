/** A real chart on a stage, with bars of its own. */

import type { ISeriesApi } from "lightweight-charts";
import { type ChartCore, createCore } from "../../src/chart/core.ts";
import type { Grid } from "../../src/chart/look.ts";
import { Average } from "../../src/data/averages.ts";
import { BarStore } from "../../src/data/bars.ts";
import type { Bar } from "../../src/data/types.ts";
import { closes, OPEN } from "../data/build.ts";
import { openStage, type Stage } from "./stage.ts";

export const TICK = 0.25;

/** Bar `index` begins at this time. */
export const at = (index: number): number => OPEN + index * 300;

/** Prices around 7000 that differ from bar to bar. */
export const prices = (length: number, first = 0): number[] =>
  Array.from({ length }, (_, index) => 28_000 + ((first + index) * 7) % 40);

export interface Scene extends ChartCore {
  readonly stage: Stage;
  readonly store: BarStore;
  readonly average: ISeriesApi<"Line">;
  /** The newest bar of the store. */
  last(): Bar;
  /** As many frames as it takes until everything has arrived. */
  settle(): void;
}

export interface SceneOptions {
  readonly length?: number;
  readonly size?: number;
  readonly isMain?: boolean;
  readonly isStill?: boolean;
  readonly grid?: Grid;
}

export function openScene(options: SceneOptions = {}): Scene {
  const { length = 200, size = 100, isMain = true, isStill = false, grid = { tickSize: TICK, decimals: 2 } } = options;
  const stage = openStage();
  stage.calm(isStill);
  const store = new BarStore();
  const values = new Average(store);
  store.reset(closes(OPEN, prices(length)), false);
  const core = createCore(stage.root, {
    role: { isMain, isPhone: false },
    source: store,
    size,
    averages: [{ frame: "5m", values, isOwn: true }],
    grid: () => grid,
  });
  const settle = (): void => {
    for (let index = 0; index < 20; index += 1) stage.frame();
  };
  settle(); // the first paint finds out how wide the axis is and asks for another one
  return {
    ...core,
    stage,
    store,
    average: core.chart.panes()[0]?.getSeries()[1] as ISeriesApi<"Line">,
    settle,
    last() {
      const bar = store.bars.at(-1);
      if (bar === undefined) throw new Error("no bar");
      return bar;
    },
  };
}
