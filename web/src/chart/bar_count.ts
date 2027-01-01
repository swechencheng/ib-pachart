/** The numbers of the bars, small and grey below their lows. Bar 1 opens the regular hours, as in the readout. */

import { effect, type ReadonlySignal } from "@preact/signals";
import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { Logical } from "lightweight-charts";
import { barNumber, type SessionIndex } from "../data/sessions.ts";
import { FIGURES, theme } from "../theme.ts";
import type { ChartCore } from "./core.ts";
import { paneView } from "./primitives.ts";

const FONT = `11px ${FIGURES}`;
/** Of two digits in that font. */
const WIDTH = 11;
const HEIGHT = 8;
/** From the low to the number. */
const GAP = 5;
/** What has to stay free between two numbers. */
const AIR = 6;
/**
 * One of so many bars has a number: every second one, and when these get too dense, one for each half hour, each hour or
 * every two hours. The last step fits the thinnest bars of the chart, so that no day is ever without its numbers.
 */
const STEPS: readonly number[] = [2, 6, 12, 24];
/** So much of its own place a candle takes to each side. */
const HALF_CANDLE = 0.38;

export interface BarCountOptions {
  readonly sessions: ReadonlySignal<SessionIndex>;
  readonly isShown: ReadonlySignal<boolean>;
  readonly yOf: (ticks: number) => number | null;
}

/** Shows the numbers until the result is called. */
export function showBarCount(
  { chart, candles, bars, repaint }: Pick<ChartCore, "chart" | "candles" | "bars" | "repaint">,
  { sessions, isShown, yOf }: BarCountOptions,
): () => void {
  const timeScale = chart.timeScale();

  /** Below the bar, and below its neighbours too where the number is so wide that it would touch them. */
  const lowAt = (index: number, spacing: number): number => {
    const reach = Math.floor(WIDTH / 2 / spacing + HALF_CANDLE);
    const near = bars.bars.slice(Math.max(0, index - reach), index + reach + 1);
    return Math.min(...near.map(({ low }) => low));
  };
  const drawNumber = (context: CanvasRenderingContext2D, index: number, number: number, spacing: number): void => {
    const [x, y] = [timeScale.logicalToCoordinate(index as Logical), yOf(lowAt(index, spacing))];
    if (x !== null && y !== null) context.fillText(String(number), x, Math.round(y) + GAP + HEIGHT);
  };
  const draw = (target: CanvasRenderingTarget2D): void => {
    const range = timeScale.getVisibleLogicalRange();
    const { barSpacing } = timeScale.options();
    const step = STEPS.find((bars) => bars * barSpacing >= WIDTH + AIR);
    if (!isShown.peek() || range === null || step === undefined) return;
    const first = Math.max(0, Math.floor(range.from));
    const visible = bars.bars.slice(first, Math.ceil(range.to) + 1);
    target.useMediaCoordinateSpace(({ context }) => {
      context.font = FONT;
      context.textAlign = "center";
      context.textBaseline = "alphabetic";
      context.fillStyle = theme.inkSoft;
      let last = Number.NEGATIVE_INFINITY;
      visible.forEach(({ time }, place) => {
        const number = barNumber(sessions.peek().at(time), time);
        // Where bars are missing, the next number can be too close to the last one.
        if (number === null || number % step !== 0 || place - last < step) return;
        drawNumber(context, first + place, number, barSpacing);
        last = place;
      });
    });
  };
  const views = [paneView("the numbers of the bars", "bottom", draw)];
  const primitive = { paneViews: () => views };
  candles.attachPrimitive(primitive);
  const stopWatching = effect(() => {
    void isShown.value;
    repaint();
  });
  return () => {
    stopWatching();
    candles.detachPrimitive(primitive);
  };
}
