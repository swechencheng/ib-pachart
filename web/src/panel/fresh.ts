import { effect, type ReadonlySignal, useSignal } from "@preact/signals";
import { useLayoutEffect } from "preact/hooks";

const FRESH_MS = 300;

/**
 * True for a moment after the meaning of a key has changed. The exit of a position whose stop has just been hit is a
 * new entry now: a press that comes so soon was meant for what the key said before.
 */
export function useFresh(meaning: ReadonlySignal<string>): ReadonlySignal<boolean> {
  const isFresh = useSignal(false);
  useLayoutEffect(() => {
    let known = meaning.peek();
    return effect(() => {
      if (meaning.value === known) return;
      known = meaning.value;
      isFresh.value = true;
      const timer = setTimeout(() => (isFresh.value = false), FRESH_MS);
      return () => clearTimeout(timer);
    });
  }, [meaning]);
  return isFresh;
}
