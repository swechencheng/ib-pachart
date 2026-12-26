/** What everything of the orders that is drawn on the canvas has in common. */

import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { IPrimitivePaneView } from "lightweight-charts";
import { guarded } from "../chart/guard.ts";

/** `context` paints physical pixels; the ratios lead to them from CSS pixels. */
export type Scope = Parameters<Parameters<CanvasRenderingTarget2D["useBitmapCoordinateSpace"]>[0]>[0];

/** `bottom` is behind the candles, `normal` above them, `top` above the drawings; only `top` follows every mouse move. */
export function paneLayer(name: string, layer: "bottom" | "normal" | "top", draw: (scope: Scope) => void): IPrimitivePaneView {
  const renderer = {
    draw: guarded(name, (target: CanvasRenderingTarget2D) => target.useBitmapCoordinateSpace(draw)),
  };
  return { zOrder: () => layer, renderer: () => renderer };
}

export const isInPane = (y: number | null, height: number): y is number => y !== null && y >= 0 && y <= height;
