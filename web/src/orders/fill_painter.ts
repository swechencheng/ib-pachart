/** The marks of the fills: a small triangle whose tip is at the price, from below for a buy, from above for a sell. */

import type { ISeriesPrimitive, Time } from "lightweight-charts";
import type { PriceChart } from "../chart/api.ts";
import { theme } from "../theme.ts";
import type { FillMark } from "./fills.ts";
import { isInPane, paneLayer, type Scope } from "./pane_layer.ts";

/** A mark and its tip, in CSS pixels. */
export interface PlacedMark {
  readonly mark: FillMark;
  readonly x: number;
  readonly y: number;
}

export interface FillPainter {
  readonly primitive: ISeriesPrimitive<Time>;
  /** The mark at this place, as it was painted last. */
  at(x: number, y: number): PlacedMark | null;
}

interface FillPainterOptions {
  readonly chart: PriceChart;
  readonly marks: () => readonly FillMark[];
}

const HEIGHT = 9;
const HALF_WIDTH = 5.5;
const EDGE = 1.5;
/** So much may the pointer be beside a mark. */
const TOUCH = 3;

const colourOf = ({ side }: FillMark): string => (side === 1 ? theme.target : theme.stop);

export function createFillPainter({ chart, marks }: FillPainterOptions): FillPainter {
  let placed: readonly PlacedMark[] = [];
  const views = [
    paneLayer("the marks of the fills", "normal", (scope) => {
      for (const mark of placed) drawMark(scope, mark);
    }),
  ];
  return {
    primitive: {
      updateAllViews() {
        placed = marks().flatMap((mark) => placeOf(mark, chart));
      },
      paneViews: () => views,
    },
    at(x, y) {
      const near = placed.filter((item) => isAt(item, x, y));
      return near.toSorted((a, b) => Math.abs(a.x - x) - Math.abs(b.x - x))[0] ?? null;
    },
  };
}

function placeOf(mark: FillMark, { chart, yOf }: PriceChart): readonly PlacedMark[] {
  const x = chart.timeScale().timeToCoordinate(mark.bar as Time);
  const y = yOf(mark.price);
  return x === null || !isInPane(y, chart.paneSize().height) ? [] : [{ mark, x, y }];
}

function isAt({ mark, x, y }: PlacedMark, atX: number, atY: number): boolean {
  const fromTip = (atY - y) * mark.side; // the foot of a buy is below its tip
  return Math.abs(atX - x) <= HALF_WIDTH + TOUCH && fromTip >= -TOUCH && fromTip <= HEIGHT + TOUCH;
}

/** Whatever closes is hollow. The dark rim keeps the others apart from a candle of the same colour. */
function drawMark({ context, horizontalPixelRatio, verticalPixelRatio }: Scope, { mark, x, y }: PlacedMark): void {
  const [tipX, tipY] = [Math.round(x * horizontalPixelRatio), Math.round(y * verticalPixelRatio)];
  const footY = tipY + HEIGHT * mark.side * verticalPixelRatio;
  const colour = colourOf(mark);
  context.beginPath();
  context.moveTo(tipX, tipY);
  context.lineTo(tipX + HALF_WIDTH * horizontalPixelRatio, footY);
  context.lineTo(tipX - HALF_WIDTH * horizontalPixelRatio, footY);
  context.closePath();
  context.fillStyle = mark.isClosing ? theme.ground : colour;
  context.strokeStyle = mark.isClosing ? colour : theme.ground;
  context.lineWidth = EDGE * verticalPixelRatio;
  context.fill();
  context.stroke();
}
