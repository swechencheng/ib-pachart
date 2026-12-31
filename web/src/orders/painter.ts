/**
 * Everything of the orders that is drawn on the canvas: their lines, the prices on the axis, the areas of a preview,
 * and what leads from a chip to its line when the chip had to make room.
 */

import type { ISeriesPrimitive, Time } from "lightweight-charts";
import type { PriceChart } from "../chart/api.ts";
import { isInPane } from "../chart/primitives.ts";
import { theme } from "../theme.ts";
import { createAxisLabels, type Label } from "./axis_labels.ts";
import type { Places } from "./layout.ts";
import { CHIP_MARGIN, type ChipsAt } from "./measures.ts";
import { paneLayer, type Scope } from "./pane_layer.ts";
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
  readonly chipsAt: ChipsAt;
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

/**
 * Computes everything at the moment it is drawn. The library updates the views of a primitive only while the scale
 * follows the bars, that is neither during a drag nor after the trader has pulled the axis.
 */
export function createPainter({ chart, chipsAt, picture, textOf }: PainterOptions): ISeriesPrimitive<Time> {
  const labels = createAxisLabels();
  const drawAreas = (scope: Scope): void => {
    for (const area of areasOf(picture().tints, chart)) fillArea(scope, area);
  };
  const drawLines = (scope: Scope): void => {
    const shown = picture();
    if (shown.isPale) scope.context.globalAlpha = PALE;
    for (const line of linesOf(shown, chart)) drawLine(scope, line);
    drawLeaders(scope, shown, chipsAt);
  };
  const views = [paneLayer("the areas of the preview", "bottom", drawAreas), paneLayer("the lines of the orders", "top", drawLines)];
  return {
    paneViews: () => views,
    priceAxisViews() {
      labels.set(labelsOf(picture(), chart, textOf));
      return labels.views();
    },
  };
}

// --- what there is to draw ------------------------------------------------------------------------------

interface RowStroke {
  readonly row: Row;
  readonly stroke: Stroke;
}

const strokesOf = (rows: readonly Row[]): readonly RowStroke[] => rows.flatMap((row) => row.strokes.map((stroke) => ({ row, stroke })));

const isSolid = ({ stroke }: RowStroke): number => Number(stroke.dash === "solid");
const solidFirst = (a: RowStroke, b: RowStroke): number => isSolid(b) - isSolid(a);
const solidLast = (a: RowStroke, b: RowStroke): number => isSolid(a) - isSolid(b);

const colourOf = ({ row, stroke }: RowStroke): string =>
  row.state === "wrong" && stroke.label === "hollow" ? theme.alarm : COLOURS[row.tone];

/** At one price a broken line lies on a solid one, so that both are seen. */
function linesOf({ rows, strong }: Picture, { chart, yOf }: PriceChart): readonly Line[] {
  const { height } = chart.paneSize();
  return strokesOf(rows).toSorted(solidFirst).flatMap((item) => {
    const { row, stroke } = item;
    const y = yOf(stroke.price);
    if (!isInPane(y, height)) return [];
    const width = (stroke.isThin ? THIN : NORMAL) + (row.key === strong ? STRONGER : 0);
    return [{ y, colour: colourOf(item), dash: stroke.dash, width }];
  });
}

/** Every price once, in the colour of the solid line one sees there: the chips tell which orders it belongs to. */
function labelsOf({ rows, isPale }: Picture, { chart, yOf }: PriceChart, textOf: (ticks: number) => string): readonly Label[] {
  const { height } = chart.paneSize();
  const byPrice = new Map<number, Label>();
  for (const item of strokesOf(rows).toSorted(solidLast)) {
    const { price, label } = item.stroke;
    const y = yOf(price);
    if (label === "none" || !isInPane(y, height)) continue;
    const isFull = label === "full" && !isPale;
    if (!isFull && byPrice.get(price)?.isFull === true) continue;
    byPrice.set(price, { text: textOf(price), y, colour: colourOf(item), isFull });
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

function drawLeaders({ context, mediaSize, horizontalPixelRatio, verticalPixelRatio }: Scope, { rows, places }: Picture, chipsAt: ChipsAt): void {
  const [chipX, lineX] = chipsAt === "left" ? [CHIP_MARGIN - 1, 2] : [mediaSize.width - CHIP_MARGIN + 1, mediaSize.width - 2];
  context.setLineDash([]);
  context.lineWidth = Math.max(1, Math.round(verticalPixelRatio));
  for (const row of rows) {
    const place = places.get(row.key);
    if (place?.isApart !== true) continue;
    context.strokeStyle = COLOURS[row.tone];
    context.beginPath();
    context.moveTo(chipX * horizontalPixelRatio, place.y * verticalPixelRatio);
    context.lineTo(lineX * horizontalPixelRatio, place.lineY * verticalPixelRatio);
    context.stroke();
  }
}
