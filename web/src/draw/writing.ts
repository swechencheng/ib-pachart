/** The text that is being written. Its words stand in a field above the chart meanwhile and not on the canvas. */

import { computed, type ReadonlySignal, signal } from "@preact/signals";
import type { Book } from "./book.ts";
import { type Drawing, shiftedOne } from "./drawing.ts";
import { fromLibrary } from "./library.ts";
import type { Surface } from "./manager.ts";
import type { Sync } from "./sync.ts";

/** The text in the field, with its old words. A new one comes into the book only with its words. */
export interface OpenText {
  readonly now: ReadonlySignal<Drawing | null>;
  set(text: Drawing | null): void;
}

/** A roll moves what is in the book, so a new text has to follow by itself. */
export function createOpenText({ shiftedBy }: Pick<Book, "shiftedBy">): OpenText {
  /** In the prices from before all shifts. */
  const text = signal<Drawing | null>(null);
  return {
    now: computed(() => (text.value === null ? null : shiftedOne(text.value, shiftedBy.value))),
    set(opened) {
      text.value = opened === null ? null : shiftedOne(opened, -shiftedBy.peek());
    },
  };
}

export interface WritingOptions {
  readonly surface: Surface;
  readonly book: Book;
  readonly sync: Sync;
  readonly tickSize: number;
}

export interface Writing {
  /** Only a text that is not locked is opened. */
  start(id: string): void;
  /** The words that were written; null leaves the old ones. A text without words is removed. */
  end(words: string | null): void;
}

export function writingInto(open: OpenText, { surface, book, sync, tickSize }: WritingOptions): Writing {
  return {
    start(id) {
      const text = surface.manager.get(id);
      if (text?.kind !== "text" || text.locked === true) return;
      open.set(fromLibrary(text, tickSize));
      sync.show();
    },
    end(words) {
      const text = open.now.peek();
      if (text === null) return;
      open.set(null);
      if (words === null) return sync.show();
      const drawings = book.drawings.peek();
      sync.write(words.trim() === "" ? drawings.filter(({ id }) => id !== text.id) : withWords(drawings, text, words));
    },
  };
}

export const withoutOpenWords = (drawings: readonly Drawing[], open: Drawing | null): readonly Drawing[] =>
  open === null ? drawings : withWords(drawings, open, "");

/** Only the words change: a roll may have moved the text since it was opened. */
function withWords(drawings: readonly Drawing[], text: Drawing, words: string): readonly Drawing[] {
  const isKnown = drawings.some(({ id }) => id === text.id);
  if (!isKnown) return [...drawings, { ...text, text: words }];
  return drawings.map((item) => (item.id === text.id ? { ...item, text: words } : item));
}
