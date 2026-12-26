// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { showLastPrice } from "../../src/chart/last_price.ts";
import { createTickScale } from "../../src/chart/scale.ts";
import { BarStore } from "../../src/data/bars.ts";
import type { BarSource } from "../../src/data/types.ts";
import { connectServer } from "../../src/net/api.ts";
import { status } from "../../src/state.ts";
import { closes } from "../data/build.ts";
import { openPage } from "../fake_page.ts";
import { at, openScene, type Scene } from "./scene.ts";
import { closeStage, type Stroke } from "./stage.ts";

let scene: Scene;
beforeEach(() => {
  scene = openScene({ isStill: true });
  openPage();
  const offset = 300_000 * 6_000_000 + 60_000 - Date.now();
  const api = { nowMs: () => Date.now() + offset };
  connectServer(api as unknown as Parameters<typeof connectServer>[0]);
  status.value = { t: "status", feed: "ready", reason: "", markets: { MES: { isOpen: true, until: 0, isStale: false } } };
});
afterEach(closeStage);

function show(options: { readonly market?: BarSource; readonly hasCountdown?: boolean } = {}): () => void {
  const { yOf } = createTickScale(scene.candles, () => 0.25);
  const textOf = (ticks: number): string => (ticks / 4).toFixed(2);
  const { market = scene.store, hasCountdown = true } = options;
  return showLastPrice(scene, { market, yOf, textOf, hasCountdown });
}
/** The labels with a colon are times; the one of the time axis has other digits. */
const textsOf = (strokes: readonly Stroke[]): string[] =>
  strokes.filter(({ name }) => name === "fillText").map(({ args }) => String(args[0]).trim());

test("the time that is left changes every second although nothing else does", () => {
  const stop = show();

  expect(textsOf(scene.stage.frame())).toContain("4:00");
  expect(textsOf(scene.stage.frame(1000))).toContain("3:59");
  expect(textsOf(scene.stage.frame(1000))).toContain("3:58");
  stop();
});

test("without a countdown there is only the price, and the chart rests", () => {
  const stop = show({ hasCountdown: false });

  const texts = textsOf(scene.stage.frame());
  expect(texts).toContain((scene.last().close / 4).toFixed(2));
  expect(texts).not.toContain("4:00");
  expect(scene.stage.frame(5000)).toHaveLength(0);
  stop();
});

test("a price whose bar is not on the chart is followed a few times per second", () => {
  const market = new BarStore();
  market.reset([...scene.store.bars, ...closes(at(400), [28_010])], false);
  const stop = show({ market, hasCountdown: false });
  expect(textsOf(scene.stage.frame())).toContain("7002.50");

  let paints = 0;
  for (let index = 1; index <= 60; index += 1) {
    market.put(closes(at(400), [28_010 + (index % 8)]));
    paints += scene.stage.frame().length > 0 ? 1 : 0;
  }

  expect(paints).toBeGreaterThan(2);
  expect(paints).toBeLessThan(6);
  market.put(closes(at(400), [28_021]));
  expect(textsOf(scene.stage.frame(300))).toContain("7005.25");
  stop();
});

test("after the end the chart shows no last price and nothing runs", () => {
  const timers = vi.getTimerCount();
  const market = new BarStore();
  market.reset(closes(at(400), [28_010]), false);
  const stop = show({ market });
  market.put(closes(at(400), [28_011]));
  expect(textsOf(scene.stage.frame())).toContain("7002.75");
  market.put(closes(at(400), [28_013]));

  stop();
  market.put(closes(at(400), [28_013]));

  expect(vi.getTimerCount()).toBe(timers);
  const texts = textsOf(scene.stage.frame());
  expect(texts).toContain("7010.00"); // the axis
  expect(texts).not.toContain("7002.75");
  expect(texts).not.toContain("7003.25");
});
