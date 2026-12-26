/** Drawings for the tests. */

import type { Drawing, Look, Point } from "../../src/draw/drawing.ts";
import type { ToolKind } from "../../src/draw/tools.ts";

export const PLAIN: Look = { color: "white", width: 1, isDashed: false };
/** The start of a bar on Friday 2027-01-08. */
export const TEN = 1_799_420_400;

export const at = (bars: number, ticks: number): Point => ({ time: TEN + bars * 300, ticks });

export const drawingOf = (kind: ToolKind, points: readonly Point[], more: Partial<Drawing> = {}): Drawing => ({
  id: `a-${kind}`,
  kind,
  points,
  look: PLAIN,
  isLocked: false,
  text: "",
  exits: null,
  ...more,
});

export const line = (id: string, ticks = 27_640): Drawing =>
  drawingOf("trend-line", [at(0, ticks), at(12, ticks + 20)], { id });

/** One of each kind. */
export const ALL_KINDS: readonly Drawing[] = [
  drawingOf("trend-line", [at(0, 27_640), at(12, 27_660)]),
  drawingOf("ray", [at(0, 27_640), at(12, 27_620)], { look: { color: "lemon", width: 2, isDashed: true } }),
  drawingOf("horizontal-line", [at(3, 27_650)], { isLocked: true }),
  drawingOf("horizontal-ray", [at(3, 27_630)]),
  drawingOf("parallel-channel", [at(0, 27_640), at(12, 27_660), at(0, 27_620)]),
  drawingOf("fib-retracement", [at(0, 27_600), at(10, 27_640)]),
  drawingOf("long-position", [at(2, 27_640), at(20, 27_640)], { exits: { stop: 16, target: 32 } }),
  drawingOf("short-position", [at(2, 27_640), at(20, 27_640)], { exits: { stop: 10, target: 25 } }),
  drawingOf("date-and-price-range", [at(2, 27_640), at(9, 27_665)]),
  drawingOf("arrow", [at(2, 27_640), at(4, 27_620)]),
  drawingOf("rectangle", [at(2, 27_640), at(9, 27_610)], { look: { color: "grey", width: 3, isDashed: false } }),
  drawingOf("text", [at(5, 27_655)], { text: "failed breakout\nsecond line" }),
];
