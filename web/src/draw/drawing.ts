/** A drawing as the page keeps it: prices in ticks, and nothing of the drawing library. */

import type { ToolKind } from "./tools.ts";

/** White, grey and four hues that no line of the chart uses, see styles/tokens.css. */
export const COLORS = ["white", "grey", "lemon", "lime", "orchid", "pink"] as const;
export type Color = (typeof COLORS)[number];

export const WIDTHS = [1, 2, 3] as const;
export type Width = (typeof WIDTHS)[number];

export interface Look {
  readonly color: Color;
  readonly width: Width;
  readonly isDashed: boolean;
}

export interface Point {
  /** The start of a bar in epoch seconds. It can be a bar that does not exist yet or is not shown. */
  readonly time: number;
  readonly ticks: number;
}

/** How far the stop and the target of a position are from its entry, in ticks, both above zero. */
export interface Exits {
  readonly stop: number;
  readonly target: number;
}

export interface Drawing {
  readonly id: string;
  readonly kind: ToolKind;
  readonly points: readonly Point[];
  readonly look: Look;
  /** It cannot be moved or deleted. */
  readonly isLocked: boolean;
  /** Empty for everything but a text. */
  readonly text: string;
  /** Null for everything but a position. */
  readonly exits: Exits | null;
}

export function withLook(drawing: Drawing, change: Partial<Look>): Drawing {
  return { ...drawing, look: { ...drawing.look, ...change } };
}

/** The prices of another contract are higher or lower by so many ticks; distances stay as they are. */
export function shifted(drawings: readonly Drawing[], ticks: number): readonly Drawing[] {
  return ticks === 0 ? drawings : drawings.map((drawing) => shiftedOne(drawing, ticks));
}

export function shiftedOne(drawing: Drawing, ticks: number): Drawing {
  return { ...drawing, points: drawing.points.map((point) => ({ ...point, ticks: point.ticks + ticks })) };
}

export function isSameDrawing(a: Drawing, b: Drawing): boolean {
  if (a === b) return true;
  return (
    a.id === b.id &&
    a.kind === b.kind &&
    a.isLocked === b.isLocked &&
    a.text === b.text &&
    a.exits?.stop === b.exits?.stop &&
    a.exits?.target === b.exits?.target &&
    isSameLook(a.look, b.look) &&
    a.points.length === b.points.length &&
    a.points.every((point, index) => point.time === b.points[index]?.time && point.ticks === b.points[index]?.ticks)
  );
}

export function isSameLook(a: Look, b: Look): boolean {
  return a.color === b.color && a.width === b.width && a.isDashed === b.isDashed;
}

export function areSameDrawings(a: readonly Drawing[], b: readonly Drawing[]): boolean {
  if (a === b) return true;
  return a.length === b.length && a.every((drawing, index) => isPair(drawing, b[index]));
}

const isPair = (a: Drawing, b: Drawing | undefined): boolean => b !== undefined && isSameDrawing(a, b);
