/**
 * Between a book of drawings and the library. The book is the truth and the library a view of it: after every
 * gesture the book is shown again, with all prices on a tick.
 */

import { batch, effect, type ReadonlySignal, signal, untracked } from "@preact/signals";
import type { Book } from "./book.ts";
import type { Drawing } from "./drawing.ts";
import { fromLibrary, isShownExactly, toLibrary } from "./library.ts";
import type { Surface } from "./manager.ts";

export interface Sync {
  /** The ids of the selected drawings. */
  readonly selection: ReadonlySignal<readonly string[]>;
  /** Show the drawings of the book. */
  show(): void;
  /** What the trader made of the drawings on the chart, as a step of the book. `finish` is for those that are new. */
  record(finish?: (drawing: Drawing) => Drawing): void;
  /** A step of the book that was not made on the chart. */
  write(drawings: readonly Drawing[]): void;
  /** Runs `action` now and whenever somebody else changes the book. */
  onChange(action: () => void): () => void;
}

/** `arrange` says what the chart shows instead of the drawings of the book. */
export function createSync(
  surface: Surface,
  book: Book,
  tickSize: number,
  arrange: (drawings: readonly Drawing[]) => readonly Drawing[],
): Sync {
  const { manager } = surface;
  const selection = signal<readonly string[]>([]);
  let isOwnChange = false;

  const show = (): void => batch(() => showDrawings(surface, arrange(book.drawings.peek()), tickSize));
  const write = (drawings: readonly Drawing[]): void => {
    isOwnChange = true;
    try {
      book.record(drawings);
    } finally {
      isOwnChange = false;
    }
    show();
  };
  manager.on("selection", (ids) => {
    selection.value = ids;
  });
  return {
    selection,
    show,
    write,
    record(finish = (drawing) => drawing) {
      const known = new Set(book.drawings.peek().map(({ id }) => id));
      const drawings = manager.drawings().map((item) => fromLibrary(item, tickSize));
      write(drawings.map((drawing) => (known.has(drawing.id) ? drawing : finish(drawing))));
    },
    onChange: (action) =>
      effect(() => {
        void book.drawings.value;
        if (!isOwnChange) untracked(action);
      }),
  };
}

/** Drawings that are on the chart already stay as they are, so the selection and the pointer do not lose them. */
function showDrawings(surface: Surface, drawings: readonly Drawing[], tickSize: number): void {
  const { manager } = surface;
  const before = manager.drawings();
  const known = new Map(before.map((item) => [item.id, item]));
  const next = drawings.map((drawing) => {
    const item = known.get(drawing.id);
    return item !== undefined && isShownExactly(item, drawing, tickSize) ? item : toLibrary(drawing, tickSize);
  });
  if (next.length === before.length && next.every((item, index) => item === before[index])) return;
  const ids = new Set(next.map(({ id }) => id));
  const kept = manager.selection().filter((id) => ids.has(id));
  const hovered = manager.hoveredId();
  manager.importJSON(next);
  manager.select(kept);
  if (hovered !== null && !ids.has(hovered)) surface.forgetHover();
}
