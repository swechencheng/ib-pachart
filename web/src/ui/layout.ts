/** What fits on the screen: everything, the five-minute chart with the panel, or that chart alone. */

import { type Layout, layout } from "../state.ts";

const WIDE_WIDTH = 1024;
const MIDDLE_WIDTH = 768;
/** No phone is wider than this across its short side, and no tablet is that narrow. */
const PHONE_SIDE = 500;

export interface Screen {
  readonly width: number;
  readonly height: number;
  readonly isTouch: boolean;
}

export function layoutFor({ width, height, isTouch }: Screen): Layout {
  const isPhone = width < MIDDLE_WIDTH || (isTouch && Math.min(width, height) < PHONE_SIDE);
  if (isPhone) return "phone";
  return width < WIDE_WIDTH ? "middle" : "wide";
}

/** Keeps `layout` right from now on. Returns the function that ends it. */
export function followWindow(): () => void {
  const measure = (): void => {
    const isTouch = matchMedia("(pointer: coarse)").matches;
    layout.value = layoutFor({ width: innerWidth, height: innerHeight, isTouch });
  };
  measure();
  window.addEventListener("resize", measure);
  return () => window.removeEventListener("resize", measure);
}
