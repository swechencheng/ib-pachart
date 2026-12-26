/** A canvas that writes down what is drawn on it, in physical pixels. */

import type { CanvasRenderingTarget2D } from "fancy-canvas";

type Point = readonly [x: number, y: number];

export interface Drawn {
  readonly kind: "line" | "shape" | "box";
  /** The corners; of a box the upper left and the lower right one. */
  readonly points: readonly Point[];
  readonly colour: string;
  readonly alpha: number;
  /** Of a line. */
  readonly width: number;
  readonly dash: readonly number[];
}

export interface RecordingCanvas {
  readonly target: CanvasRenderingTarget2D;
  readonly drawn: readonly Drawn[];
}

const FRESH = { fillStyle: "#000000", strokeStyle: "#000000", globalAlpha: 1, lineWidth: 1, lineJoin: "miter" };

export function createCanvas(size: { readonly width: number; readonly height: number }, ratio = 1): RecordingCanvas {
  const drawn: Drawn[] = [];
  let path: readonly Point[] = [];
  let dash: readonly number[] = [];
  const context = {
    ...FRESH,
    setLineDash: (parts: readonly number[]) => void (dash = [...parts]),
    beginPath: () => void (path = []),
    moveTo: (x: number, y: number) => void (path = [...path, [x, y]]),
    lineTo: (x: number, y: number) => void (path = [...path, [x, y]]),
    closePath: () => undefined,
    stroke: () => note("line", path, context.strokeStyle),
    fill: () => note("shape", path, context.fillStyle),
    fillRect: (x: number, y: number, width: number, height: number) =>
      note("box", [[x, y], [x + width, y + height]], context.fillStyle),
  };
  const note = (kind: Drawn["kind"], points: readonly Point[], colour: string): void =>
    void drawn.push({ kind, points, colour, alpha: context.globalAlpha, width: context.lineWidth, dash });
  // The target of the library: what a renderer sets does not outlive its turn.
  const target = {
    useBitmapCoordinateSpace: (draw: (scope: unknown) => unknown) => {
      Object.assign(context, FRESH);
      dash = [];
      return draw({
        context,
        mediaSize: size,
        bitmapSize: { width: size.width * ratio, height: size.height * ratio },
        horizontalPixelRatio: ratio,
        verticalPixelRatio: ratio,
      });
    },
  } as unknown as CanvasRenderingTarget2D;
  return { target, drawn };
}
