// @vitest-environment happy-dom
/**
 * A trader and a market that do anything at any time. Whatever has happened, the chart has to tell the truth as soon as it
 * has come to rest. Every seed is a story, and a failure tells what happened last.
 */

import { signal } from "@preact/signals";
import { afterEach, expect, test } from "vitest";
import { showLatestKey } from "../../src/chart/latest_key.ts";
import { measuresOf } from "../../src/chart/look.ts";
import { showReadout } from "../../src/chart/readout.tsx";
import { Average } from "../../src/data/averages.ts";
import { BarStore } from "../../src/data/bars.ts";
import type { Bar } from "../../src/data/types.ts";
import { closes, higherAverage, OPEN } from "../data/build.ts";
import { openScene, prices, type Scene, TICK } from "./scene.ts";
import { closeStage } from "./stage.ts";

/** The odd ones are about the five-minute chart, the even ones about a longer one. */
const STORIES = Array.from({ length: 16 }, (_, index) => index + 1);
const STEPS = 30;
const SIZE = 300;

interface Story extends Scene {
  readonly isMain: boolean;
  /** A whole number from `from` to `to`; the same ones for the same seed. */
  dice(from: number, to: number): number;
  /** How far the mouse is from the left edge of the pane; null when it is somewhere else. */
  mouse(): number | null;
}
/** What becomes of the picture if nothing else happens; `any` when this test cannot say it. */
type Picture = "still" | "new" | "any";
interface Act {
  readonly picture: Picture;
  run(story: Story): void;
}
type Acts = Readonly<Record<string, Act>>;

afterEach(closeStage);

const moved = (bar: Bar, ticks: number): Bar => {
  const close = bar.close + ticks;
  return { ...bar, close, high: Math.max(bar.high, close), low: Math.min(bar.low, close) };
};
const next = ({ time, close }: Bar, ticks: number): Bar => moved({ time: time + 300, open: close, high: close, low: close, close }, ticks);
const isBeforeHole = ({ time }: Bar, index: number, bars: readonly Bar[]): boolean => (bars[index + 1]?.time ?? 0) - time > 300;
/** Every fortieth bar is missing, some are in the chart and some before it. */
const contract = (dice: Story["dice"]): readonly Bar[] =>
  closes(OPEN, prices(dice(3 * SIZE, 3 * SIZE + 40), dice(0, 9))).filter((_, index) => index % 40 !== 7);

const EVERYDAY: Acts = {
  "a trade": { picture: "still", run: ({ store, last, dice }) => store.put([moved(last(), dice(-9, 9))]) },
  "a new bar": { picture: "still", run: ({ store, last, dice }) => store.put([next(last(), dice(-9, 9))]) },
};
const SURPRISES: Acts = {
  "a late trade": { picture: "still", run: ({ store, last, dice }) => store.put([moved(last(), dice(-9, 9)), next(last(), dice(-9, 9))]) },
  "a trade that is taken back": {
    picture: "still",
    run({ store, last }) {
      const { time, open } = last();
      store.put([{ time, open, high: open, low: open, close: open }]);
    },
  },
  "a correction": {
    picture: "still",
    run: ({ store, dice }) => store.put(store.bars.slice(-dice(2, 2 * SIZE)).slice(0, 1).map((bar) => ({ ...bar, high: bar.high + 5 }))),
  },
  "a bar that was missing": {
    picture: "still",
    run: ({ store, dice }) => store.put(store.bars.filter(isBeforeHole).slice(-dice(1, 12)).slice(0, 1).map((bar) => next(bar, 1))),
  },
  "a reconnect": { picture: "still", run: ({ store, last, dice }) => store.reset([...store.bars, next(last(), dice(-9, 9))], true) },
  "another contract": { picture: "new", run: ({ store, dice }) => store.reset(contract(dice), false) },
};

const wheel = ({ chart }: Story, deltaX: number, deltaY: number): void =>
  void chart.chartElement().dispatchEvent(new WheelEvent("wheel", { deltaX, deltaY, clientX: 300, bubbles: true, cancelable: true }));
const TRADER: Acts = {
  zooms: { picture: "any", run: (story) => wheel(story, 0, story.dice(0, 1) === 0 ? 100 : -100) },
  scrolls: { picture: "any", run: (story) => wheel(story, story.dice(-3000, 1000), 0) },
  "points at a bar": { picture: "still", run: ({ point, dice }) => point(dice(0, 420), dice(0, 260)) },
  "leaves the chart": { picture: "still", run: ({ leave }) => leave() },
  "sets the scale": {
    picture: "still",
    run({ candles, last, dice }) {
      const middle = last().close * TICK + dice(-9, 9);
      candles.priceScale().setVisibleRange({ from: middle - 6, to: middle + 6 });
    },
  },
  "presses Latest": { picture: "any", run: ({ stage }) => stage.root.querySelector<HTMLElement>(".latest")?.click() },
  "changes the window": { picture: "still", run: ({ stage, dice }) => stage.resize(dice(500, 1200), dice(300, 700)) },
};

function begin(seed: number): Story {
  let state = seed;
  const dice = (from: number, to: number): number => {
    state = (state * 48_271) % 2_147_483_647;
    return from + (state % (to - from + 1));
  };
  const isMain = seed % 2 === 1;
  const scene = openScene({ size: SIZE, isMain });
  scene.store.reset(contract(dice), false);
  showReadout(scene.stage.root, scene, { name: signal("MESH7 5m"), textOf: String, numberOf: () => null, isCounted: signal(true), isPhone: false });
  showLatestKey(scene.stage.root, scene);
  scene.settle();
  let mouse: number | null = null;
  return {
    ...scene,
    isMain,
    dice,
    point(x, y) {
      mouse = x;
      scene.point(x, y);
    },
    leave() {
      mouse = null;
      scene.leave();
    },
    mouse: () => mouse,
  };
}

/** Up to four things, with or without a frame between them. Now and then nobody looks at the page meanwhile. */
function happen(story: Story): { readonly picture: Picture; readonly told: string } {
  const { stage, dice } = story;
  const isHidden = dice(1, 6) === 1;
  const known = isHidden ? [EVERYDAY, SURPRISES] : [EVERYDAY, SURPRISES, TRADER];
  const chosen = Array.from({ length: dice(1, 4) }, () => {
    const acts = Object.entries(known[dice(0, known.length - 1)] ?? {});
    return acts[dice(0, acts.length - 1)] ?? [];
  });
  if (isHidden) stage.hide(true);
  for (const [, act] of chosen) {
    act?.run(story);
    if (dice(0, 1) === 0) stage.frame();
  }
  if (isHidden) stage.hide(false);
  const picture = chosen.findLast(([, act]) => act?.picture !== "still")?.[1]?.picture ?? "still";
  return { picture, told: `${isHidden ? "while the page is hidden: " : ""}${chosen.map(([name]) => name).join(", ")}` };
}

/** What is wrong in a paint while things still move. */
function mistakesIn({ drawn, bars }: Story): readonly string[] {
  const candles = drawn();
  const { time = 0, high = 0, low = 0, close = 0 } = candles.at(-1) ?? {};
  return [
    ...(close > high || close < low ? [`the close ${close} is not between ${low} and ${high}`] : []),
    ...(bars.bars[candles.length - 1]?.time === time ? [] : ["the newest candle is not at the place of its bar"]),
  ];
}

/** Until everything has arrived. The texts come right after their frame. */
async function rest({ settle }: Story): Promise<void> {
  settle();
  await Promise.resolve();
}

/** The bar at the right edge and how much of it is there, and the pixels between the edge and the newest bar. */
function edgeOf({ chart, bars, room }: Story): { readonly time: number | null; readonly part: number; readonly room: number } {
  const edge = bars.bars.length - 1 + chart.timeScale().scrollPosition();
  return { time: bars.bars[Math.floor(edge)]?.time ?? null, part: edge % 1, room: room() };
}

function expectBars({ store, bars, drawn, average, higher }: Story, told: string): void {
  expect(drawn(), told).toEqual(bars.bars);
  const copy = new BarStore();
  const lines = [[average, new Average(copy)], [higher, higherAverage(copy)]] as const;
  copy.reset(store.bars, false);
  for (const [series, values] of lines) {
    const line = bars.bars.map(({ time }, index) => ({ time, value: values.at(bars.start + index) }));
    expect(series.data(), told).toEqual(line.flatMap(({ time, value }) => (value === null ? [] : [{ time, value: value * TICK }])));
  }
}

function expectTexts({ stage, bars, candles, chart, mouse, last }: Story, told: string): void {
  const [scale, { width, height }, pointer] = [chart.timeScale(), chart.paneSize(), mouse()];
  const time = pointer === null ? null : scale.coordinateToTime(pointer);
  const { open, high, low, close } = bars.bars.find((bar) => bar.time === time) ?? last();
  const readout = Array.from(stage.root.querySelectorAll("dl > div:not(.bar-number) dd"), (part) => part.textContent);
  expect(readout, told).toEqual([open, high, low, close].map(String));

  const x = Number(scale.logicalToCoordinate((bars.bars.length - 1) as never));
  const y = Number(candles.priceToCoordinate(last().close * TICK));
  const isNewestShown = x - scale.options().barSpacing / 2 < width && y >= 0 && y <= height;
  expect(stage.root.querySelector<HTMLElement>(".latest")?.hidden, told).toBe(isNewestShown);
}

test.each(STORIES)("whatever happens, the chart tells the truth when it rests (story %i)", async (seed) => {
  const story = begin(seed);
  const { room } = measuresOf({ isMain: story.isMain, isPhone: false });
  const roomNow = (): number => Math.min(room, story.chart.paneSize().width / 3);
  const mistakes: string[] = [];
  story.onPaint(() => mistakes.push(...mistakesIn(story)));

  for (let step = 0; step < STEPS; step += 1) {
    const before = edgeOf(story);
    const { picture, told } = happen(story);
    await rest(story);

    expect(mistakes, told).toEqual([]);
    expectBars(story, told);
    expectTexts(story, told);
    const now = edgeOf(story);
    if (picture === "new") expect(now.room, told).toBeCloseTo(roomNow(), 3);
    if (picture === "still" && before.time === null) expect(now.room, told).toBeCloseTo(before.room, 3);
    if (picture === "still" && before.time !== null) expect([now.time, now.part], told).toEqual([before.time, expect.closeTo(before.part, 3)]);
  }
});
