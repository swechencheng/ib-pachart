/**
 * Below the ticket rows come and go, and the keys of the others move up or down. A press that comes right after that was
 * aimed at what was there before. So a key does not react to the pointer for a moment after it has appeared or moved.
 */

const SETTLE_MS = 300;
/** A pressed key goes down by one pixel; a row that comes or goes moves the others by more than twenty. */
const SLACK_PX = 4;

/** Where a key is on the screen. */
interface Place {
  readonly left: number;
  readonly top: number;
  /** Since when it has been here, by `performance.now()`. */
  readonly since: number;
}

const places = new WeakMap<Element, Place>();

/** Watches the keys in `root`. Returns the function that ends it. */
export function watchPlaces(root: HTMLElement): () => void {
  const look = (): void => remember(root, performance.now());
  // Who scrolls sees what comes under the pointer.
  const onScroll = (): void => remember(root, null);
  const observer = new MutationObserver(look);
  observer.observe(root, { childList: true, characterData: true, subtree: true });
  root.addEventListener("scroll", onScroll, { capture: true, passive: true });
  window.addEventListener("resize", look); // a phone that is turned: everything has moved, and perhaps no text changes
  look();
  return () => {
    observer.disconnect();
    root.removeEventListener("scroll", onScroll, { capture: true });
    window.removeEventListener("resize", look);
  };
}

/** `since` is the time from which a key counts as moved; null when that was the trader's own doing. */
function remember(root: HTMLElement, since: number | null): void {
  for (const key of root.querySelectorAll("button")) {
    const { left, top } = key.getBoundingClientRect();
    const known = places.get(key);
    const isThere = known !== undefined && Math.abs(known.left - left) + Math.abs(known.top - top) < SLACK_PX;
    if (!isThere) places.set(key, { left, top, since: since ?? known?.since ?? performance.now() });
  }
}

export function isSteady(key: EventTarget | null): boolean {
  const place = key instanceof Element ? places.get(key) : undefined;
  return place === undefined || performance.now() - place.since >= SETTLE_MS;
}
