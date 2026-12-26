/**
 * Below the ticket rows come and go, and the keys of the others move up or down. A press that comes right after that was
 * aimed at what was there before. So a key does not react to the pointer for a moment after it has appeared or moved.
 */

const SETTLE_MS = 300;

interface Place {
  readonly left: number;
  readonly top: number;
  /** Since when the key has been here, by `performance.now()`. */
  readonly since: number;
}

const places = new WeakMap<Element, Place>();

/** Watches the keys in `root`. Returns the function that ends it. */
export function watchPlaces(root: HTMLElement): () => void {
  const look = (): void => {
    const since = performance.now();
    for (const key of root.querySelectorAll("button")) {
      const [left, top] = [key.offsetLeft, key.offsetTop];
      const known = places.get(key);
      if (known?.left !== left || known.top !== top) places.set(key, { left, top, since });
    }
  };
  const observer = new MutationObserver(look);
  observer.observe(root, { childList: true, subtree: true });
  look();
  return () => observer.disconnect();
}

export function isSteady(key: EventTarget | null): boolean {
  const place = key instanceof Element ? places.get(key) : undefined;
  return place === undefined || performance.now() - place.since >= SETTLE_MS;
}
