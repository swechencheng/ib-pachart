/**
 * The document of drawings on the server, docs/protocol.md 5. Its prices are decimal. It can be older than this
 * page or damaged, so nothing in it is taken for granted.
 */

import { COLORS, type Drawing, type Exits, type Look, type Point, WIDTHS } from "./drawing.ts";
import { findTool, type Tool } from "./tools.ts";

const VERSION = 1;

/** What the page writes. The server takes exactly these fields. */
export interface DrawingsDocument {
  readonly version: typeof VERSION;
  /** Delivery month of the contract the prices belong to, "YYYYMM". */
  readonly month: string;
  readonly drawings: readonly Entry[];
}

/** What the server answers, with prices in ticks. */
export interface StoredDrawings {
  /** Delivery month of the active contract. */
  readonly month: string;
  /** Ticks to add to every price, because the drawings belong to an earlier contract; null when nobody knows. */
  readonly shift: number | null;
  readonly drawings: readonly Drawing[];
  /** How many entries make no sense. */
  readonly damaged: number;
}

interface Entry {
  readonly id: string;
  readonly kind: string;
  /** Time and price. */
  readonly points: readonly (readonly [number, number])[];
  readonly color: string;
  readonly width: number;
  readonly dashed: boolean;
  readonly locked?: true;
  readonly text?: string;
  /** Distances from the entry of a position. */
  readonly stop?: number;
  readonly target?: number;
}

export type Fields = Readonly<Record<string, unknown>>;

export function writeDocument(month: string, drawings: readonly Drawing[], tickSize: number): DrawingsDocument {
  return { version: VERSION, month, drawings: drawings.map((drawing) => entryOf(drawing, tickSize)) };
}

function entryOf({ id, kind, points, look, isLocked, text, exits }: Drawing, tickSize: number): Entry {
  return {
    id,
    kind,
    points: points.map(({ time, ticks }) => [time, ticks * tickSize]),
    color: look.color,
    width: look.width,
    dashed: look.isDashed,
    ...(isLocked && { locked: true }),
    ...(text !== "" && { text }),
    ...(exits !== null && { stop: exits.stop * tickSize, target: exits.target * tickSize }),
  };
}

/** Null when it cannot be read at all. Single entries that make no sense are left out and counted. */
export function readDocument(raw: unknown, tickSize: number): StoredDrawings | null {
  if (!isFields(raw) || raw["version"] !== VERSION) return null;
  const { month, shift, drawings: entries } = raw;
  if (typeof month !== "string" || !Array.isArray(entries)) return null;
  if (shift !== null && !isWhole(shift)) return null;
  const drawings = new Map<string, Drawing>();
  for (const entry of entries) {
    const drawing = readEntry(entry, tickSize);
    if (drawing !== null && !drawings.has(drawing.id)) drawings.set(drawing.id, drawing);
  }
  return { month, shift, drawings: [...drawings.values()], damaged: entries.length - drawings.size };
}

function readEntry(raw: unknown, tickSize: number): Drawing | null {
  if (!isFields(raw)) return null;
  const { id, text, locked } = raw;
  const tool = findTool(raw["kind"]);
  const points = tool === null ? null : readPoints(raw["points"], tool, tickSize);
  if (typeof id !== "string" || id === "" || tool === null || points === null) return null;
  const isPosition = tool.kind === "long-position" || tool.kind === "short-position";
  const exits = isPosition ? readExits(raw, tickSize) : null;
  if (isPosition && exits === null) return null;
  const words = tool.kind === "text" && typeof text === "string" ? text : "";
  if (tool.kind === "text" && words.trim() === "") return null;
  return { id, kind: tool.kind, points, look: readLook(raw), isLocked: locked === true, text: words, exits };
}

function readPoints(raw: unknown, tool: Tool, tickSize: number): readonly Point[] | null {
  if (!Array.isArray(raw) || raw.length !== tool.points) return null;
  const points = raw.map((item: unknown) => {
    const [time, price]: readonly unknown[] = Array.isArray(item) ? item : [];
    return isWhole(time) && isNumber(price) ? { time, ticks: Math.round(price / tickSize) } : null;
  });
  return points.includes(null) ? null : points.filter((point) => point !== null);
}

function readExits({ stop, target }: Fields, tickSize: number): Exits | null {
  if (!isNumber(stop) || !isNumber(target)) return null;
  const exits = { stop: Math.round(stop / tickSize), target: Math.round(target / tickSize) };
  return exits.stop > 0 && exits.target > 0 ? exits : null;
}

/** A look can be wrong without spoiling the drawing. */
export function readLook({ color, width, dashed }: Fields): Look {
  return {
    color: COLORS.find((item) => item === color) ?? "white",
    width: WIDTHS.find((item) => item === width) ?? 1,
    isDashed: dashed === true,
  };
}

export function isFields(raw: unknown): raw is Fields {
  return typeof raw === "object" && raw !== null && !Array.isArray(raw);
}

const isNumber = (raw: unknown): raw is number => Number.isFinite(raw);
const isWhole = (raw: unknown): raw is number => Number.isInteger(raw);
