/** Small helpers for drawing on the canvas of a chart. */

import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { IPrimitivePaneView } from "lightweight-charts";
import { guarded } from "./guard.ts";

type Draw = (target: CanvasRenderingTarget2D) => void;

/** `bottom` is behind the candles; `top` lies above everything and is painted again whenever the mouse moves. */
export function paneView(name: string, layer: "bottom" | "top", draw: Draw): IPrimitivePaneView {
  const renderer = { draw: guarded(name, draw) };
  return { zOrder: () => layer, renderer: () => renderer };
}

export const isInPane = (y: number | null, height: number): y is number => y !== null && y >= 0 && y <= height;
