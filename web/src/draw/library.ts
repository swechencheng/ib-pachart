/** Between the page's drawings and those of lightweight-charts-drawing, which count in decimal prices. */

import type { UTCTimestamp } from "lightweight-charts";
import { type DrawingStyle, factoryStyleFor, type Drawing as LibraryDrawing, type LevelDef } from "lightweight-charts-drawing";
import { theme } from "../theme.ts";
import { type Color, COLORS, type Drawing, type Exits, isSameDrawing, type Look } from "./drawing.ts";
import { findTool, type ToolKind } from "./tools.ts";

export const HEX: Readonly<Record<Color, string>> = {
  white: theme.ink,
  grey: theme.inkFaint,
  lemon: theme.drawLemon,
  lime: theme.drawLime,
  orchid: theme.drawOrchid,
  pink: theme.drawPink,
};

const FIB_LEVELS = [0, 0.5, 1, 1.5, 2] as const;
/** How much of the ground shows through a filled area, in per cent. */
const FILL_TRANSPARENCY = 90;
/** Both ends of a moved line lie equally far from a tick. In the middle between two they must not part. */
const ROUNDING_BIAS = 1e-6;

/** The library would write quantities and amounts on a position. Ours are in position_labels.ts. */
const NO_STATS: DrawingStyle["positionStats"] = {
  tpPriceOffset: false,
  tpPercentOffset: false,
  tpTickOffset: false,
  tpAmount: false,
  tpPL: false,
  openClosePL: false,
  qty: false,
  riskRewardRatio: false,
  slPriceOffset: false,
  slPercentOffset: false,
  slTickOffset: false,
  slAmount: false,
  slPL: false,
};

/** The complete style of a drawing; the library stores a copy in each one. */
export function libraryStyle(kind: ToolKind, look: Look): DrawingStyle {
  const color = HEX[look.color];
  const style: DrawingStyle = {
    ...factoryStyleFor(kind),
    color,
    width: look.width,
    lineStyle: look.isDashed ? "dashed" : "solid",
    showPriceLabels: false,
    backgroundColor: color,
    transparency: FILL_TRANSPARENCY,
  };
  const level = (coeff: number): LevelDef => ({
    coeff,
    color,
    visible: true,
    width: look.width,
    style: look.isDashed ? "dashed" : "solid",
  });
  switch (kind) {
    case "parallel-channel":
      return { ...style, levels: [level(0), { ...level(0.5), width: 1, style: "dashed" }, level(1)] };
    case "fib-retracement":
      return {
        ...style,
        levels: FIB_LEVELS.map(level),
        reverse: true, // zero at the first click
        fillBackground: false,
        fibTrendLine: { visible: false, color, width: 1, style: "dashed" },
      };
    case "date-and-price-range":
      return { ...style, showVolume: false, showPercentPriceRange: false, labelBackgroundColor: theme.key, textColor: theme.ink };
    case "long-position":
    case "short-position":
      return { ...style, stopColor: theme.stop, targetColor: theme.target, positionStats: NO_STATS };
    default:
      return style;
  }
}

export function toLibrary(drawing: Drawing, tickSize: number): LibraryDrawing {
  const { id, kind, look, exits, text, isLocked } = drawing;
  const levels = exits === null ? {} : { stopLevel: exits.stop * tickSize, profitLevel: exits.target * tickSize };
  // The library's type ties every kind to a tuple of points; the number of points comes from tools.ts.
  return {
    id,
    kind,
    points: drawing.points.map(({ time, ticks }) => ({ time: time as UTCTimestamp, price: ticks * tickSize })),
    style: { ...libraryStyle(kind, look), ...levels },
    text,
    locked: isLocked,
  } as LibraryDrawing;
}

/** With every price on a tick. */
export function fromLibrary(drawing: LibraryDrawing, tickSize: number): Drawing {
  const tool = findTool(drawing.kind);
  if (tool === null) throw new Error(`there is no tool for ${drawing.kind}`);
  const isPosition = tool.kind === "long-position" || tool.kind === "short-position";
  return {
    id: drawing.id,
    kind: tool.kind,
    points: drawing.points.map(({ time, price }) => ({ time: Number(time), ticks: toTicks(price, tickSize) })),
    look: lookOf(drawing.style),
    isLocked: drawing.locked === true,
    text: drawing.text ?? "",
    exits: isPosition ? exitsOf(drawing.style, tickSize) : null,
  };
}

/** False too while the library holds a price between two ticks, as after a drag. */
export function isShownExactly(inLibrary: LibraryDrawing, drawing: Drawing, tickSize: number): boolean {
  const isOnTick = (price: number | undefined): boolean =>
    price === undefined || price === toTicks(price, tickSize) * tickSize;
  const { stopLevel, profitLevel } = inLibrary.style;
  return (
    isSameDrawing(fromLibrary(inLibrary, tickSize), drawing) &&
    inLibrary.points.every((point) => isOnTick(point.price)) &&
    isOnTick(stopLevel) &&
    isOnTick(profitLevel)
  );
}

const toTicks = (price: number, tickSize: number): number => Math.round(price / tickSize + ROUNDING_BIAS);

function exitsOf({ stopLevel, profitLevel }: DrawingStyle, tickSize: number): Exits {
  return {
    stop: Math.max(1, toTicks(stopLevel ?? 0, tickSize)),
    target: Math.max(1, toTicks(profitLevel ?? 0, tickSize)),
  };
}

function lookOf({ color, width, lineStyle }: DrawingStyle): Look {
  return {
    color: COLORS.find((name) => HEX[name] === color) ?? "white",
    width: width === 2 || width === 3 ? width : 1,
    isDashed: lineStyle === "dashed",
  };
}
