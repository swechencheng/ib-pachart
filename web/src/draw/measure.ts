/** How wide numbers are on the canvas. */

import { FIGURES } from "../theme.ts";

/** Where there is no canvas: a digit is about so wide, in parts of the size. */
const GLYPH = 0.5;

let context: CanvasRenderingContext2D | null | undefined;

/** In pixels, for a text in the font of the numbers. */
export function figuresWidth(words: string, size: number): number {
  if (context === undefined) context = document.createElement("canvas").getContext("2d");
  if (context === null) return words.length * size * GLYPH;
  context.font = `${size}px ${FIGURES}`;
  return context.measureText(words).width;
}
