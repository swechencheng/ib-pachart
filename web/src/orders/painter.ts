/**
 * Everything of the orders that is drawn on the canvas: their lines, the prices on the axis, the areas of a preview,
 * and what leads from a chip to its line when the chip had to make room.
 */

import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { IPrimitivePaneView, ISeriesPrimitive, Time } from "lightweight-charts";
import type { PriceChart } from "../chart/api.ts";
import { guarded } from "../chart/guard.ts";
import { theme } from "../theme.ts";
import { createAxisLabels, type Label } from "./axis_labels.ts";
import type { Places } from "./layout.ts";
import { CHIP_MARGIN } from "./measures.ts";
import type { Tint } from "./preview_rows.ts";
import type { Row, Stroke, Tone } from "./rows.ts";

export interface Picture {
  readonly rows: readonly Row[];
  readonly tints: readonly Tint[];
  readonly places: Places;
  /** The row under the pointer or in the hand. */
  readonly strong: string | null;
  /** Nothing can be changed now. */
  readonly isPale: boolean;
}

export interface PainterOptions {
  readonly chart: PriceChart;
  readonly picture: () => Picture;
  readonly textOf: (ticks: number) => string;
}

interface Line {
  readonly y: number;
  readonly colour: string;
  readonly dash: Stroke["dash"];
  readonly width: number;
}

interface Area {
  readonly left: number;
  readonly top: number;
  readonly bottom: number;
  readonly colour: string;
}

type Scope = Parameters<Parameters<CanvasRenderingTarget2D["useBitmapCoordinateSpace"]>[0]>[0];

export const COLOURS: Readonly<Record<Tone, string>> = {
  entry: theme.entry,
  stop: theme.stop,
  target: theme.target,
  exit: theme.ink,
  position: theme.ink,
};
const DASHES: Readonly<Record<Stroke["dash"], readonly number[]>> = { solid: [], dashed: [6, 4], dotted: [2, 3] };
const THIN = 1;
const NORMAL = 1.5;
/** Added to the line under the pointer. */
const STRONGER = 1;
const PALE = 0.45;
const TINT = 0.13;

export function createPainter({ chart, picture, textOf }: PainterOptions): ISeriesPrimitive<Time> {
  const labels = createAxisLabels();
  let lines: readonly Line[] = [];
  let areas: readonly Area[] = [];

  const drawAreas = (target: CanvasRenderingTarget2D): void =>
    target.useBitmapCoordinateSpace((scope) => {
      for (const area of areas) fillArea(scope, area);
    });
  const drawLines = (target: CanvasRenderingTarget2D): void =>
    target.useBitmapCoordinateSpace((scope) => {
      const { rows, places, isPale } = picture();
      if (isPale) scope.context.globalAlpha = PALE;
      for (const line of lines) drawLine(scope, line);
      drawLeaders(scope, rows, places);
    });
  const views = [layer("bottom", drawAreas), layer("top", drawLines)];

  return {
    updateAllViews() {
      const shown = picture();
      const { height } = chart.chart.paneSize();
      lines = linesOf(shown, chart, height);
      labels.set(labelsOf(shown, chart, height, textOf));
      areas = areasOf(shown.tints, chart);
    },
    paneViews: () => views,
    priceAxisViews: () => labels.views(),
  };
}

function layer(zOrder: "bottom" | "top", draw: (target: CanvasRenderingTarget2D) => void): IPrimitivePaneView {
  const renderer = { draw: guarded(`the ${zOrder} layer of the orders`, draw) };
  return { zOrder: () => zOrder, renderer: () => renderer };
}

// --- what there is to draw ------------------------------------------------------------------------------

const colourOf = ({ tone, state }: Row, { label }: Stroke): string =>
  state === "wrong" && label === "hollow" ? theme.alarm : COLOURS[tone];

const isVisible = (y: number | null, height: number): y is number => y !== null && y >= 0 && y <= height;

function linesOf({ rows, strong }: Picture, { yOf }: PriceChart, height: number): readonly Line[] {
  return rows.flatMap((row) =>
    row.strokes.flatMap((stroke) => {
      const y = yOf(stroke.price);
      if (!isVisible(y, height)) return [];
      const width = (stroke.isThin ? THIN : NORMAL) + (row.key === strong ? STRONGER : 0);
      return [{ y, colour: colourOf(row, stroke), dash: stroke.dash, width }];
    }),
  );
}

/** Every price once, however many orders there are at it: the chips tell what they are. */
function labelsOf({ rows, isPale }: Picture, { yOf }: PriceChart, height: number, textOf: (ticks: number) => string): readonly Label[] {
  const byPrice = new Map<number, Label>();
  for (const row of rows) {
    for (const stroke of row.strokes) {
      const y = yOf(stroke.price);
      if (stroke.label === "none" || !isVisible(y, height)) continue;
      const isFull = stroke.label === "full" && !isPale;
      const known = byPrice.get(stroke.price);
      if (known !== undefined && (known.isFull || !isFull)) continue;
      byPrice.set(stroke.price, { text: textOf(stroke.price), y, colour: colourOf(row, stroke), isFull });
    }
  }
  return [...byPrice.values()];
}

function areasOf(tints: readonly Tint[], chart: PriceChart): readonly Area[] {
  const left = tints.length === 0 ? null : newestX(chart);
  if (left === null) return [];
  return tints.flatMap(({ from, to, tone }) => {
    const [a, b] = [chart.yOf(from), chart.yOf(to)];
    return a === null || b === null ? [] : [{ left, top: Math.min(a, b), bottom: Math.max(a, b), colour: COLOURS[tone] }];
  });
}

/** Where the newest bar is. For a moment it may be known here and not to the library yet. */
function newestX({ chart, bars }: PriceChart): number | null {
  const scale = chart.timeScale();
  const places = bars.bars.slice(-2).map(({ time }) => scale.timeToCoordinate(time as Time));
  return places.findLast((x) => x !== null) ?? null;
}

// --- how it is drawn ------------------------------------------------------------------------------------

function fillArea({ context, bitmapSize, horizontalPixelRatio, verticalPixelRatio }: Scope, { left, top, bottom, colour }: Area): void {
  const x = Math.max(0, Math.round(left * horizontalPixelRatio));
  const [upper, lower] = [Math.round(top * verticalPixelRatio), Math.round(bottom * verticalPixelRatio)];
  if (x >= bitmapSize.width) return;
  context.globalAlpha = TINT;
  context.fillStyle = colour;
  context.fillRect(x, upper, bitmapSize.width - x, lower - upper);
}

/** Exactly on physical pixels, otherwise a thin line gets blurred. */
function drawLine({ context, bitmapSize, horizontalPixelRatio, verticalPixelRatio }: Scope, { y, colour, dash, width }: Line): void {
  const thickness = Math.max(1, Math.round(width * verticalPixelRatio));
  const middle = Math.round(y * verticalPixelRatio) - Math.floor(thickness / 2) + thickness / 2;
  context.strokeStyle = colour;
  context.lineWidth = thickness;
  context.setLineDash(DASHES[dash].map((part) => part * horizontalPixelRatio));
  context.beginPath();
  context.moveTo(0, middle);
  context.lineTo(bitmapSize.width, middle);
  context.stroke();
}

function drawLeaders({ context, mediaSize, horizontalPixelRatio, verticalPixelRatio }: Scope, rows: readonly Row[], places: Places): void {
  context.setLineDash([]);
  context.lineWidth = Math.max(1, Math.round(verticalPixelRatio));
  for (const row of rows) {
    const place = places.get(row.key);
    if (place?.isApart !== true) continue;
    context.strokeStyle = COLOURS[row.tone];
    context.beginPath();
    context.moveTo((mediaSize.width - CHIP_MARGIN + 1) * horizontalPixelRatio, place.y * verticalPixelRatio);
    context.lineTo((mediaSize.width - 2) * horizontalPixelRatio, place.lineY * verticalPixelRatio);
    context.stroke();
  }
}
