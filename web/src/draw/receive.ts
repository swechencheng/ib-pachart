/** What becomes of the drawings of the page when the server has answered. */

import type { Book } from "./book.ts";
import { takeSteps } from "./carry.ts";
import type { StoredDrawings } from "./document.ts";
import { type Drawing, shifted } from "./drawing.ts";

/** What the page knows about the document on the server. */
export interface Known {
  /** The prices of the book belong to the contract of this delivery month. */
  readonly month: string;
  /** What the server had when it answered last, in these prices. */
  readonly drawings: readonly Drawing[];
  /** It has to be written again in any case: with other prices, or because nobody knows whether the last save arrived. */
  readonly isDue: boolean;
}

export interface Received {
  readonly known: Known;
  /** What the trader has to be told, often nothing. */
  readonly warnings: readonly string[];
}

export interface ReceiveOptions {
  readonly family: string;
  readonly tickSize: number;
  /** Null for the first answer. */
  readonly before: Known | null;
  /** The book holds a change that the server does not have. */
  readonly isUnsaved: boolean;
}

/** Whether drawings stand at the prices of an earlier contract and nobody knows by how much those are off. */
export function isUnshifted({ month, shift, drawings }: StoredDrawings, before: Known | null): boolean {
  if (shift !== null) return false;
  // What is drawn before the first answer has the prices of the chart already.
  return before === null ? drawings.length > 0 : before.month !== month;
}

export function receive(book: Book, stored: StoredDrawings, options: ReceiveOptions): Received {
  const { month, damaged } = stored;
  const { before, isUnsaved } = options;
  const shift = stored.shift ?? 0;
  const drawings = shifted(stored.drawings, shift);
  const hasRolled = before !== null && before.month !== month;
  // The server has nothing with the old prices any more, so nobody knows by how much those of the page are off.
  const isOff = hasRolled && stored.shift === 0;
  if (before === null) openFirst(book, month, drawings, options);
  else if (isOff && (!isUnsaved || drawings.length > 0)) {
    // No wrong prices over drawings with right ones, and none of the steps before may bring them back.
    book.restore({ past: [], present: drawings, future: [] });
  } else {
    if (hasRolled) book.shift(shift);
    if (!isUnsaved) book.open(drawings); // else the newest change of the trader wins
  }
  return {
    known: { month, drawings, isDue: shift !== 0 },
    warnings: [
      ...(isUnshifted(stored, before) ? [UNSHIFTED] : []),
      ...(isOff && isUnsaved ? [ROLLED_BEFORE_SAVED] : []),
      ...(damaged > 0 ? [damagedText(damaged)] : []),
    ],
  };
}

/** What the trader has drawn before the server answered comes on top. */
function openFirst(book: Book, month: string, drawings: readonly Drawing[], { family, tickSize }: ReceiveOptions): void {
  const early = book.drawings.peek();
  const steps = early.length === 0 ? takeSteps(family, month, drawings, tickSize) : null;
  if (steps !== null) return book.restore(steps);
  book.open(drawings);
  if (early.length > 0) book.record([...drawings, ...early]);
}

const UNSHIFTED = "The contract has rolled, but nobody knows the price difference. The drawings stay at their old prices.";
const ROLLED_BEFORE_SAVED = "The contract rolled before your last change was saved. Check the drawings.";

const damagedText = (count: number): string =>
  count === 1
    ? "1 of the saved drawings is damaged and left out."
    : `${count} of the saved drawings are damaged and left out.`;
