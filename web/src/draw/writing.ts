/** The text that is being written. Its words stand in a field above the chart meanwhile and not on the canvas. */

import type { Signal } from "@preact/signals";
import type { Book } from "./book.ts";
import type { Drawing } from "./drawing.ts";
import { fromLibrary } from "./library.ts";
import type { Surface } from "./manager.ts";
import type { Sync } from "./sync.ts";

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

/** `open` holds the text with its old words. A new one comes into the book only with its words. */
export function writingInto(open: Signal<Drawing | null>, { surface, book, sync, tickSize }: WritingOptions): Writing {
  return {
    start(id) {
      const text = surface.manager.get(id);
      if (text?.kind !== "text" || text.locked === true) return;
      open.value = fromLibrary(text, tickSize);
      sync.show();
    },
    end(words) {
      const text = open.peek();
      if (text === null) return;
      open.value = null;
      sync.write(withWords(book.drawings.peek(), text, words ?? text.text));
    },
  };
}

export const withoutOpenWords = (drawings: readonly Drawing[], open: Drawing | null): readonly Drawing[] =>
  open === null ? drawings : withDrawing(drawings, { ...open, text: "" });

const withWords = (drawings: readonly Drawing[], text: Drawing, words: string): readonly Drawing[] =>
  words.trim() === "" ? drawings.filter(({ id }) => id !== text.id) : withDrawing(drawings, { ...text, text: words });

function withDrawing(drawings: readonly Drawing[], changed: Drawing): readonly Drawing[] {
  const isKnown = drawings.some(({ id }) => id === changed.id);
  return isKnown ? drawings.map((item) => (item.id === changed.id ? changed : item)) : [...drawings, changed];
}
