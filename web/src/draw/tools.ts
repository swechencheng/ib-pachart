/** The drawing tools: their names, their keys and how many points a drawing of theirs has. */

import type { DrawingKind } from "lightweight-charts-drawing";

export type ToolKind = Extract<
  DrawingKind,
  | "trend-line"
  | "ray"
  | "horizontal-line"
  | "horizontal-ray"
  | "parallel-channel"
  | "fib-retracement"
  | "long-position"
  | "short-position"
  | "date-and-price-range"
  | "arrow"
  | "rectangle"
  | "text"
>;

export interface Tool {
  readonly kind: ToolKind;
  readonly name: string;
  /** `KeyboardEvent.code` of the key that starts the tool together with Alt, which is Option on a Mac. */
  readonly code: string;
  readonly isShifted: boolean;
  /** Of a finished drawing. A position has two, although one click places it. */
  readonly points: number;
}

const tool = (kind: ToolKind, name: string, letter: string, points: number, isShifted = false): Tool => ({
  kind,
  name,
  code: `Key${letter}`,
  isShifted,
  points,
});

/** In the order of the toolbar. */
export const TOOLS: readonly Tool[] = [
  tool("trend-line", "Trend line", "T", 2),
  tool("ray", "Ray", "Y", 2),
  tool("horizontal-line", "Horizontal line", "H", 1),
  tool("horizontal-ray", "Horizontal ray", "J", 1),
  tool("parallel-channel", "Channel", "P", 3),
  tool("fib-retracement", "Fib levels", "F", 2),
  tool("long-position", "Long position", "L", 2),
  tool("short-position", "Short position", "S", 2),
  tool("date-and-price-range", "Date and price range", "D", 2),
  tool("arrow", "Arrow", "A", 2),
  tool("rectangle", "Rectangle", "R", 2, true),
  tool("text", "Text", "X", 1),
];

const byKind = new Map<string, Tool>(TOOLS.map((item) => [item.kind, item]));

/** Null for a kind of which this page has no tool. */
export function findTool(kind: unknown): Tool | null {
  return typeof kind === "string" ? (byKind.get(kind) ?? null) : null;
}

export function toolOf(kind: ToolKind): Tool {
  const found = findTool(kind);
  if (found === null) throw new Error(`there is no tool for ${kind}`);
  return found;
}

/** The place of the key counts: with Option a Mac makes other characters of the letters. */
export function toolForKey(event: KeyboardEvent): Tool | null {
  if (!event.altKey || event.ctrlKey || event.metaKey) return null;
  return TOOLS.find((item) => item.code === event.code && item.isShifted === event.shiftKey) ?? null;
}

export function keyText({ code, isShifted }: Tool, isMac: boolean): string {
  const letter = code.slice("Key".length);
  return isMac ? `⌥${isShifted ? "⇧" : ""}${letter}` : `Alt+${isShifted ? "Shift+" : ""}${letter}`;
}

/** What the keys are called on this computer. */
export const isMac = (): boolean => /Mac|iPhone|iPad/.test(navigator.userAgent);
