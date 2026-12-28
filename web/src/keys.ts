/** One key handler for the page, so that the parts of it cannot fight over a key. No shortcut ever sends an order. */

/** Returns true when the key is used up. */
export type KeyHandler = (event: KeyboardEvent) => boolean;

/** Who is asked first: a drag that Escape ends, then the drawings, then everything else. */
export const KeyOrder = { drag: 0, drawings: 1, page: 2 } as const;
export type KeyOrder = (typeof KeyOrder)[keyof typeof KeyOrder];

interface Entry {
  readonly order: KeyOrder;
  readonly handler: KeyHandler;
}

let entries: readonly Entry[] = [];

/** Returns the function that takes the handler away again. */
export function addKeyHandler(order: KeyOrder, handler: KeyHandler): () => void {
  const entry: Entry = { order, handler };
  entries = [...entries, entry].sort((a, b) => a.order - b.order);
  return () => {
    entries = entries.filter((item) => item !== entry);
  };
}

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

/** The keys belong to a dialog as long as it is open: Escape closes it, and that is all. */
function hasDialog(): boolean {
  return document.querySelector("dialog[open]") !== null;
}

/**
 * A key that stays down would go on pressing whatever has the focus by then. Who holds the space bar to trade the real
 * account would be back on paper at once, because the account key gets the focus again when the question has gone.
 */
function pressesAgain({ repeat, key, target }: KeyboardEvent): boolean {
  return repeat && (key === "Enter" || key === " ") && target instanceof HTMLButtonElement;
}

/** Call it once at the start. */
export function listenToKeys(target: Window): () => void {
  const onKey = (event: KeyboardEvent): void => {
    if (event.isComposing || isTyping(event.target)) return;
    const isUsed = !hasDialog() && entries.some((entry) => entry.handler(event));
    if (isUsed || pressesAgain(event)) event.preventDefault();
  };
  target.addEventListener("keydown", onKey);
  return () => target.removeEventListener("keydown", onKey);
}
