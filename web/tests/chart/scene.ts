/** A real chart on a stage, with bars of its own. */

import type { CandlestickData, ISeriesApi, Time } from "lightweight-charts";
import { type ChartCore, createCore } from "../../src/chart/core.ts";
import { type Grid, measuresOf } from "../../src/chart/look.ts";
import { Average } from "../../src/data/averages.ts";
import { BarStore } from "../../src/data/bars.ts";
import type { Bar } from "../../src/data/types.ts";
import { bar, closes, higherAverage, OPEN } from "../data/build.ts";
import { openStage, type Stage } from "./stage.ts";

export const TICK = 0.25;

/** What there is beside the newest candle when the trader follows the market. */
export const ROOM = measuresOf({ isMain: true, isPhone: false }).room;

/** Bar `index` begins at this time. */
export const at = (index: number): number => OPEN + index * 300;

/** Bar `index` with a single price. */
export const flat = (index: number): Bar => bar(at(index), 28_000, 28_000, 28_000, 28_000);

/** Prices around 7000 that differ from bar to bar. */
export const prices = (length: number, first = 0): number[] =>
  Array.from({ length }, (_, index) => 28_000 + ((first + index) * 7) % 40);

export interface Scene extends ChartCore {
  readonly stage: Stage;
  readonly store: BarStore;
  readonly average: ISeriesApi<"Line">;
  readonly higher: ISeriesApi<"Line">;
  /** The newest bar of the store. */
  last(): Bar;
  /** The candles on the chart, in ticks. */
  drawn(): readonly Bar[];
  /** The time of the bar in the middle of the picture and where it is, to a thousandth of a pixel. */
  picture(): readonly [unknown, string | undefined];
  /** Scrolls until so many bars are to the right of the picture. */
  lookBack(bars: number): void;
  /** As many frames as it takes until everything has arrived. */
  settle(): void;
  /** Moves the mouse to a place in the pane. */
  point(x: number, y: number): void;
  /** Takes the mouse out of the pane. */
  leave(): void;
  /** Pixels between the newest candle and the right edge of the pane. */
  room(): number;
}

export interface SceneOptions {
  readonly length?: number;
  readonly size?: number;
  readonly isMain?: boolean;
  readonly isStill?: boolean;
  readonly grid?: Grid;
  /** Of the whole chart, with its axis. */
  readonly width?: number;
}

export function openScene(options: SceneOptions = {}): Scene {
  const { length = 200, size = 100, isMain = true, isStill = false, grid = { tickSize: TICK, decimals: 2 }, width: whole } = options;
  const stage = openStage(whole);
  stage.calm(isStill);
  const store = new BarStore();
  const values = new Average(store);
  const higher = higherAverage(store);
  store.reset(closes(OPEN, prices(length)), false);
  const core = createCore(stage.root, {
    role: { isMain, isPhone: false },
    source: store,
    size,
    averages: [
      { frame: "5m", values, isOwn: true },
      { frame: "15m", values: higher, isOwn: false },
    ],
    grid: () => grid,
  });
  const settle = (): void => {
    for (let index = 0; index < 20; index += 1) stage.frame();
  };
  settle(); // the first paint finds out how wide the axis is and asks for another one
  const time = core.chart.timeScale();
  const { width, height } = core.chart.paneSize();
  const canvases = Array.from(core.chart.chartElement().querySelectorAll("canvas"));
  const upper = canvases.filter((canvas) => canvas.width === width && canvas.height === height)[1];
  const mouse = (type: string, clientX = 0, clientY = 0): void =>
    void upper?.dispatchEvent(new MouseEvent(type, { clientX, clientY, bubbles: true }));
  return {
    ...core,
    stage,
    store,
    average: core.chart.panes()[0]?.getSeries()[1] as ISeriesApi<"Line">,
    higher: core.chart.panes()[0]?.getSeries()[2] as ISeriesApi<"Line">,
    settle,
    point(x, y) {
      mouse("mouseenter", x, y);
      mouse("mousemove", x, y);
    },
    leave: () => mouse("mouseleave"),
    room: () => time.scrollPosition() * time.options().barSpacing,
    drawn: () => (core.candles.data() as readonly CandlestickData<Time>[]).map(ticksOf),
    picture() {
      const index = time.coordinateToLogical(300);
      if (index === null) throw new Error("no bars");
      return [core.candles.dataByIndex(index)?.time, time.logicalToCoordinate(index)?.toFixed(3)];
    },
    lookBack: (bars) => time.scrollToPosition(-bars, false),
    last() {
      const bar = store.bars.at(-1);
      if (bar === undefined) throw new Error("no bar");
      return bar;
    },
  };
}

const ticksOf = ({ time, open, high, low, close }: CandlestickData<Time>): Bar =>
  bar(Number(time), open / TICK, high / TICK, low / TICK, close / TICK);
