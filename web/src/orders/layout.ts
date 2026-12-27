/**
 * Where the chips lie: on the outer side of their line, where they hide no bars, and neither on each other nor on
 * the last price. The places of the last frame are an input, because a chip changes sides only for a good reason.
 */

import { byImportance, type Row } from "./rows.ts";
import { type Block, GAP, stack } from "./stack.ts";

export type Placeable = Pick<Row, "key" | "kind" | "price" | "side" | "strokes">;

export interface PaneFrame {
  /** Above it no chip may lie: something else is there. */
  readonly top: number;
  readonly height: number;
  readonly chipHeight: number;
  /** Null while there is no last price. */
  readonly lastY: number | null;
  readonly yOf: (ticks: number) => number | null;
  /** The row in the hand or under the pointer: its chip keeps its distance from its line. */
  readonly steady: string | null;
}

export interface Place {
  readonly lineY: number;
  /** The middle of the chip. */
  readonly y: number;
  readonly side: 1 | -1;
  /** Where the line is when its price is not visible. */
  readonly edge: "up" | "down" | null;
  /** It had to make room: something has to show which line it belongs to. */
  readonly isApart: boolean;
  readonly isAboveLast: boolean;
}

export type Places = ReadonlyMap<string, Place>;

/** Between a line and its chip. */
const TOUCH = 1;
/** A chip that is farther away from its line than this does not seem to touch it any more. */
const NEARLY = 4;
/** Above and below the last price. */
const AIR = 4;
/** So much more room than needed must there be before a chip returns to a side that was too full. */
const SLACK = 10;
/** A chip that hides its own line is worse than one that is far away from it. */
const OWN_LINE_COST = 100;
const LAST_PRICE_COST = 1e6;
/** Its place is the wish of the next frame: whatever it gives way now adds up with every paint. */
const STEADY_COST = 1e15;
const LAST_PRICE = "last price";

interface Ranked extends Placeable {
  /** Of several chips at one line the one with the highest rank lies next to it. */
  readonly rank: number;
}

/** A chip before the others are considered. */
interface Wish extends Ranked {
  readonly lineY: number;
  readonly y: number;
  readonly side: 1 | -1;
  readonly isSteady: boolean;
  readonly isAboveLast: boolean;
  readonly before: Place | undefined;
}

export function placeChips(rows: readonly Placeable[], pane: PaneFrame, before: Places): Places {
  const ranked = rows.toSorted(byImportance).map((row, rank) => ({ ...row, rank }));
  const wishes = ranked.flatMap((row) => wishOf(row, pane, before.get(row.key)) ?? []).sort(byLine);
  const lasting = placeLasting(
    wishes.filter(({ kind }) => kind !== "preview"),
    pane,
  );
  return placePreview(
    wishes.filter(({ kind }) => kind === "preview"),
    lasting,
    pane,
  );
}

function wishOf(row: Ranked, pane: PaneFrame, before: Place | undefined): Wish | null {
  const lineY = pane.yOf(row.price);
  if (lineY === null) return null;
  const side = row.side ?? sideAway(lineY, pane, before);
  const natural = lineY + side * (pane.chipHeight / 2 + TOUCH);
  const isSteady = row.key === pane.steady;
  const y = isSteady && before?.edge === null ? lineY + before.y - before.lineY : natural;
  return { ...row, lineY, y, side, isSteady, isAboveLast: isAboveLast(y, isSteady, pane, before), before };
}

/** Away from the last price; it has to be well on the other side of the line before the chip turns around. */
function sideAway(lineY: number, { lastY, chipHeight }: PaneFrame, before: Place | undefined): 1 | -1 {
  if (lastY === null) return before?.side ?? -1;
  const away = lineY < lastY ? -1 : 1;
  return before === undefined || Math.abs(lineY - lastY) > chipHeight * 1.5 ? away : before.side;
}

/** A chip that wants to lie on the last price stays on the side where it was. */
function isAboveLast(y: number, isSteady: boolean, { lastY, chipHeight }: PaneFrame, before: Place | undefined): boolean {
  if (lastY === null) return false;
  const isFree = Math.abs(y - lastY) >= chipHeight / 2 + GAP + AIR;
  return isFree || isSteady || before === undefined ? y < lastY : before.isAboveLast;
}

function placeLasting(wishes: readonly Wish[], pane: PaneFrame): Places {
  const { lastY, top, height, chipHeight } = pane;
  const [above, below] = sharedOut(wishes, pane);
  const blockOf = (wish: Wish): Block => ({ key: wish.key, y: wish.y, height: chipHeight, ...costOf(wish) });
  const blocks = isInside(lastY, pane)
    ? [...above.map(blockOf), lastPriceAt(lastY), ...below.map(blockOf)]
    : wishes.map(blockOf);
  const ys = stack(blocks, top, height);
  const placed = (isAbove: boolean) => (wish: Wish) => [wish.key, placeOf(wish, ys.get(wish.key) ?? wish.y, isAbove, pane)] as const;
  return new Map([...above.map(placed(true)), ...below.map(placed(false))]);
}

const lastPriceAt = (y: number): Block => ({ key: LAST_PRICE, y, height: AIR * 2, up: LAST_PRICE_COST, down: LAST_PRICE_COST });

const costOf = ({ side, isSteady }: Wish): Pick<Block, "up" | "down"> =>
  isSteady ? { up: STEADY_COST, down: STEADY_COST } : { up: side === 1 ? OWN_LINE_COST : 1, down: side === 1 ? 1 : OWN_LINE_COST };

/** The chips above and below the last price. When one side is too full its nearest chips go to the other one. */
function sharedOut(wishes: readonly Wish[], pane: PaneFrame): readonly [readonly Wish[], readonly Wish[]] {
  const above = wishes.filter((wish) => wish.isAboveLast);
  const below = wishes.filter((wish) => !wish.isAboveLast);
  const { lastY, top, height, chipHeight } = pane;
  if (!isInside(lastY, pane)) return [above, below];
  const placesIn = (room: number, nearest: Wish | undefined): number =>
    Math.max(0, Math.floor((room - AIR - (isReturning(nearest) ? SLACK : 0)) / (chipHeight + GAP)));
  const upper = placesIn(lastY - top, above.at(-1));
  const lower = placesIn(height - lastY, below[0]);
  const down = Math.min(Math.max(0, above.length - upper), Math.max(0, lower - below.length));
  const up = Math.min(Math.max(0, below.length - lower), Math.max(0, upper - above.length));
  const kept = above.length - down;
  return [
    [...above.slice(0, kept), ...below.slice(0, up)].sort(byLine),
    [...above.slice(kept), ...below.slice(up)].sort(byLine),
  ];
}

/** From top to bottom; at one line first the chips above it, then those below it. */
const byLine = (a: Wish, b: Wish): number => a.lineY - b.lineY || a.side - b.side || (b.rank - a.rank) * a.side;

const isReturning = (wish: Wish | undefined): boolean => wish?.before !== undefined && wish.before.isAboveLast !== wish.isAboveLast;

/** They come and go with the pointer, so they take the free place next to their line and push nobody. */
function placePreview(wishes: readonly Wish[], lasting: Places, pane: PaneFrame): Places {
  const middle = pane.height / 2;
  const farthestFirst = [...wishes].sort((a, b) => Math.abs(b.lineY - middle) - Math.abs(a.lineY - middle));
  return farthestFirst.reduce<Places>((places, wish) => {
    const y = nearestFree(wish.y, places, pane);
    return new Map([...places, [wish.key, placeOf(wish, y, pane.lastY !== null && y < pane.lastY, pane)]]);
  }, lasting);
}

function nearestFree(wished: number, places: Places, pane: PaneFrame): number {
  const { chipHeight, lastY } = pane;
  const [highest, lowest] = [pane.top + chipHeight / 2, pane.height - chipHeight / 2];
  const y = Math.min(Math.max(wished, highest), lowest);
  const taken = [...places.values()].map((place) => ({ y: place.y, reach: chipHeight + GAP }));
  if (isInside(lastY, pane)) taken.push({ y: lastY, reach: chipHeight / 2 + GAP + AIR });
  const isFree = (at: number): boolean =>
    at >= highest && at <= lowest && taken.every((block) => Math.abs(at - block.y) > block.reach - 0.01);
  const candidates = [y, ...taken.flatMap((block) => [block.y - block.reach, block.y + block.reach])];
  return candidates.filter(isFree).sort((a, b) => Math.abs(a - y) - Math.abs(b - y))[0] ?? y;
}

function placeOf({ lineY, side }: Wish, y: number, isAbove: boolean, { height, chipHeight }: PaneFrame): Place {
  const edge = lineY < 0 ? "up" : lineY > height ? "down" : null;
  const isApart = edge === null && Math.abs(y - lineY) > chipHeight / 2 + TOUCH + NEARLY;
  return { lineY, y, side, edge, isApart, isAboveLast: isAbove };
}

/** Whether the last price is where chips can be. */
const isInside = (y: number | null, { top, height }: PaneFrame): y is number => y !== null && y >= top && y <= height;
