/** The prices of yesterday and today: rays behind the candles that tell their names while the crosshair is near them. */

import { effect, type ReadonlySignal } from "@preact/signals";
import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { Logical, MouseEventParams } from "lightweight-charts";
import { indexAt } from "../data/bars.ts";
import type { Level, LevelName } from "../data/levels.ts";
import type { LevelChoice } from "../settings.ts";
import { FIGURES, theme } from "../theme.ts";
import type { ChartCore } from "./core.ts";
import { paneView } from "./primitives.ts";

/** So near, in pixels, the crosshair has to be. */
const NEAR = 5;
const FONT = `13px ${FIGURES}`;
const ROW = 18;
/** From the line to the names. */
const GAP = 4;
/** From the names to the right edge of the pane, where the orders have their keys. */
const MARGIN = 20;
const PADDING = 5;

interface Look {
  readonly text: string;
  readonly colour: string;
  readonly dash: readonly number[];
}
const LOOKS: Readonly<Record<LevelName, Look>> = {
  yesterdayHigh: { text: "Yesterday high", colour: theme.yesterday, dash: [] },
  yesterdayLow: { text: "Yesterday low", colour: theme.yesterday, dash: [] },
  yesterdayClose: { text: "Yesterday close", colour: theme.yesterday, dash: [6, 4] },
  todayHigh: { text: "Today high", colour: theme.today, dash: [] },
  todayLow: { text: "Today low", colour: theme.today, dash: [] },
  todayOpen: { text: "Today open", colour: theme.today, dash: [2, 3] },
};

export interface LevelsOptions {
  readonly levels: ReadonlySignal<readonly Level[]>;
  readonly shown: ReadonlySignal<LevelChoice>;
  readonly yOf: (ticks: number) => number | null;
  readonly textOf: (ticks: number) => string;
}

interface Ray extends Look {
  readonly y: number;
  readonly price: number;
  readonly since: number;
}

type Scope = Parameters<Parameters<CanvasRenderingTarget2D["useBitmapCoordinateSpace"]>[0]>[0];

/** Shows the levels until the result is called. */
export function showLevels(
  { chart, candles, bars, repaint }: Pick<ChartCore, "chart" | "candles" | "bars" | "repaint">,
  { levels, shown, yOf, textOf }: LevelsOptions,
): () => void {
  let crosshair: number | null = null;
  const timeScale = chart.timeScale();

  const rays = (height: number): readonly Ray[] =>
    levels.peek().flatMap(({ name, price, since }) => {
      const y = shown.peek()[name] ? yOf(price) : null;
      return y === null || y < 0 || y > height ? [] : [{ ...LOOKS[name], y, price, since }];
    });
  const startOf = ({ since }: Ray): number => timeScale.logicalToCoordinate(indexAt(bars.bars, since) as Logical) ?? 0;

  const drawLines = (target: CanvasRenderingTarget2D): void =>
    target.useBitmapCoordinateSpace((scope) => {
      for (const ray of rays(scope.mediaSize.height)) drawRay(scope, ray, startOf(ray));
    });
  const drawNames = (target: CanvasRenderingTarget2D): void => {
    const pointer = crosshair;
    if (pointer === null) return;
    target.useMediaCoordinateSpace(({ context, mediaSize }) => {
      const near = rays(mediaSize.height).filter(({ y }) => Math.abs(y - pointer) <= NEAR);
      drawRows(context, near, mediaSize.width - MARGIN, textOf);
    });
  };
  const views = [paneView("the levels", "bottom", drawLines), paneView("the names of the levels", "top", drawNames)];
  const primitive = { paneViews: () => views };

  const onCrosshair = ({ point }: MouseEventParams): void => void (crosshair = point?.y ?? null);
  chart.subscribeCrosshairMove(onCrosshair);
  candles.attachPrimitive(primitive);
  const stopWatching = effect(() => {
    void shown.value;
    repaint();
  });
  return () => {
    stopWatching();
    chart.unsubscribeCrosshairMove(onCrosshair);
    candles.detachPrimitive(primitive);
  };
}

/** On physical pixels, otherwise a thin line gets blurred. The dashes belong to the bar and move with it. */
function drawRay({ context, bitmapSize, horizontalPixelRatio, verticalPixelRatio }: Scope, { y, colour, dash }: Ray, start: number): void {
  const width = Math.max(1, Math.floor(verticalPixelRatio));
  const middle = Math.round(y * verticalPixelRatio) + (width % 2) / 2;
  const left = Math.round(start * horizontalPixelRatio);
  if (left >= bitmapSize.width) return;
  context.strokeStyle = colour;
  context.lineWidth = width;
  context.setLineDash(dash.map((part) => part * horizontalPixelRatio));
  context.lineDashOffset = Math.max(0, -left);
  context.beginPath();
  context.moveTo(Math.max(0, left), middle);
  context.lineTo(bitmapSize.width, middle);
  context.stroke();
}

/** One row for each level, the highest first, above all of their lines or, near the upper edge, below them. */
function drawRows(context: CanvasRenderingContext2D, rays: readonly Ray[], right: number, textOf: (ticks: number) => string): void {
  const rows = rays.toSorted((a, b) => b.price - a.price);
  const [highest, lowest] = [rows[0], rows.at(-1)];
  if (highest === undefined || lowest === undefined) return;
  const above = highest.y - GAP - rows.length * ROW;
  const top = above >= 0 ? above : lowest.y + GAP;
  context.font = FONT;
  context.textAlign = "right";
  context.textBaseline = "middle";
  rows.forEach(({ text, colour, price }, index) => {
    const words = `${text} ${textOf(price)}`;
    const width = Math.ceil(context.measureText(words).width) + 2 * PADDING;
    context.fillStyle = theme.ground;
    context.fillRect(right - width, top + index * ROW, width, ROW);
    context.fillStyle = colour;
    context.fillText(words, right - PADDING, top + (index + 0.5) * ROW);
  });
}
