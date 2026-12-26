/** Puts the shapes of the drawing library into the look of the page: its own handles, and lines on whole pixels. */

import type { Pt, Scene, SceneItem } from "lightweight-charts-drawing";
import { theme } from "../theme.ts";

const HANDLE_RADIUS = 4.5;
/** The library frames a text in a blue that means an entry on this page. */
const FRAME_COLORS: Readonly<Record<string, string>> = {
  "#2962ff": theme.inkSoft,
  "rgba(41, 98, 255, 0.4)": theme.inkFaint,
};

export interface DressOptions {
  readonly isSelected: boolean;
  /** The number of the handle under the pointer, -1 when there is none. */
  readonly hoveredHandle: number;
  readonly pixelRatio: number;
}

export function dress(scene: Scene, options: DressOptions): Scene {
  return scene.flatMap((item): Scene => {
    switch (item.t) {
      case "anchors":
        return item.pts.map((point, index) => handle(point, item.squares?.includes(index) ?? false, index, options));
      case "path":
        return [{ ...item, fill: FRAME_COLORS[item.fill ?? ""] ?? item.fill }];
      case "line":
        return [sharpLine(item, options.pixelRatio)];
      case "rect":
        return [sharpBox(item, options.pixelRatio)];
      case "group":
        return [item.transform === undefined ? { ...item, items: dress(item.items, options) } : item];
      default:
        return [item];
    }
  });
}

function handle({ x, y }: Pt, isSquare: boolean, index: number, options: DressOptions): SceneItem {
  const paint = {
    fill: index === options.hoveredHandle ? theme.ink : theme.ground,
    stroke: theme.ink,
    strokeWidth: options.isSelected ? 2 : 1.5,
  };
  const side = 2 * HANDLE_RADIUS - 1;
  return isSquare
    ? { t: "rect", x: x - side / 2, y: y - side / 2, w: side, h: side, rx: 2, ...paint }
    : { t: "circle", cx: x, cy: y, r: HANDLE_RADIUS, ...paint };
}

type Line = Extract<SceneItem, { t: "line" }>;
type Box = Extract<SceneItem, { t: "rect" }>;

function sharpLine(line: Line, ratio: number): Line {
  const { a, b } = line;
  const isLevel = a.y === b.y;
  if (!isLevel && a.x !== b.x) return line;
  const { width, place } = pixels(line.strokeWidth ?? 1, ratio);
  if (isLevel) return { ...line, a: { x: a.x, y: place(a.y) }, b: { x: b.x, y: place(b.y) }, strokeWidth: width };
  return { ...line, a: { x: place(a.x), y: a.y }, b: { x: place(b.x), y: b.y }, strokeWidth: width };
}

function sharpBox(box: Box, ratio: number): Box {
  if (box.rx !== undefined) return box;
  const hasBorder = box.stroke !== undefined && box.stroke !== "none";
  const { width, place } = pixels(hasBorder ? (box.strokeWidth ?? 1) : 0, ratio);
  const [x, y] = [place(box.x), place(box.y)];
  const sides = { x, y, w: place(box.x + box.w) - x, h: place(box.y + box.h) - y };
  return hasBorder ? { ...box, ...sides, strokeWidth: width } : { ...box, ...sides };
}

/** A stroke of whole pixels, as the chart makes its own, and where its middle has to be so that it covers them fully. */
function pixels(width: number, ratio: number): { readonly width: number; place(at: number): number } {
  const count = width === 0 ? 0 : Math.max(1, Math.floor(width * ratio));
  const isOdd = count % 2 === 1;
  return {
    width: count / ratio,
    place: (at) => (isOdd ? Math.floor(at * ratio) + 0.5 : Math.round(at * ratio)) / ratio,
  };
}
