/** Behind everything: a touch of light outside of the regular hours and a hairline at the open of each session. */

import type { ReadonlySignal } from "@preact/signals";
import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { Logical } from "lightweight-charts";
import { indexAt } from "../data/bars.ts";
import type { Hours, SessionIndex } from "../data/sessions.ts";
import { BAR_SECONDS, type Bar } from "../data/types.ts";
import { theme } from "../theme.ts";
import type { ChartCore } from "./core.ts";
import { paneView } from "./primitives.ts";

const LIGHT = `${theme.key}73`;
const LINE = theme.edge;

export interface SessionsOptions {
  readonly sessions: ReadonlySignal<SessionIndex>;
  readonly hours: ReadonlySignal<Hours>;
}

/** Shows the sessions until the result is called. */
export function showSessions(
  { chart, candles, bars }: Pick<ChartCore, "chart" | "candles" | "bars">,
  { sessions, hours }: SessionsOptions,
): () => void {
  const timeScale = chart.timeScale();
  const xAt = (index: number): number => timeScale.logicalToCoordinate(index as Logical) ?? 0;

  const draw = (target: CanvasRenderingTarget2D): void => {
    const shown = bars.bars;
    const { opens, quiet } = partsOf(shown, sessions.peek());
    target.useBitmapCoordinateSpace(({ context, bitmapSize, horizontalPixelRatio }) => {
      const [first, spacing] = [xAt(0), xAt(1) - xAt(0)];
      const leftOf = (index: number): number => {
        const x = Math.round((first + (index - 0.5) * spacing) * horizontalPixelRatio);
        return Math.min(Math.max(x, 0), bitmapSize.width);
      };
      const fill = (from: number, to: number): void => context.fillRect(from, 0, to - from, bitmapSize.height);
      context.fillStyle = LIGHT;
      for (const [from, to] of hours.peek() === "all" ? quiet : []) if (leftOf(to) > leftOf(from)) fill(leftOf(from), leftOf(to));
      context.fillStyle = LINE;
      for (const x of opens.map(leftOf)) if (x > 0 && x < bitmapSize.width) fill(x, x + 1);
    });
  };
  const views = [paneView("the background of the sessions", "bottom", draw)];
  const primitive = { paneViews: () => views };
  candles.attachPrimitive(primitive);
  return () => candles.detachPrimitive(primitive);
}

interface Parts {
  /** The first bar of each session. */
  readonly opens: readonly number[];
  /** Outside of the regular hours: from this bar up to that one, which is not a part of it. */
  readonly quiet: readonly (readonly [from: number, to: number])[];
}

/** All in places on the chart. What is still to come of the running session has its places too. */
function partsOf(bars: readonly Bar[], { all }: SessionIndex): Parts {
  const last = bars.at(-1);
  if (last === undefined) return { opens: [], quiet: [] };
  const newest = bars.length - 1;
  const placeOf = (time: number): number => {
    const index = indexAt(bars, time);
    return index <= newest ? index : newest + Math.ceil((time - last.time) / BAR_SECONDS);
  };
  const begun = all.filter(({ open }) => open <= last.time);
  const opens = begun.map(({ open }) => placeOf(open));
  const regular = begun.filter(({ rthOpen, rthClose }) => rthOpen < rthClose);
  // From the end of the regular hours to their next beginning is one part, in which one session ends and another begins.
  const from = [opens[0] ?? 0, ...regular.map(({ rthClose }) => placeOf(rthClose))];
  const to = [...regular.map(({ rthOpen }) => placeOf(rthOpen)), placeOf(begun.at(-1)?.close ?? 0)];
  return { opens: opens.filter((index) => index > 0), quiet: from.map((place, index) => [place, to[index] ?? place]) };
}
