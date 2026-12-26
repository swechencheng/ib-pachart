/** Counts the seconds until the running bar closes, by the server's clock. */

import { computed, effect, untracked } from "@preact/signals";
import { BAR_SECONDS } from "../data/types.ts";
import { server } from "../net/api.ts";
import { market, status } from "../state.ts";

const SECOND = 1000;

/**
 * Calls `show` on every full second, with null while the market is closed. Nothing runs while the page is hidden.
 * Returns the function that stops it.
 */
export function startCountdown(show: (left: number | null) => void): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const isOpen = computed(() => {
    const symbol = market.value?.symbol;
    return symbol !== undefined && (status.value?.markets[symbol]?.isOpen ?? false);
  });
  const count = (): void => {
    const now = server().nowMs();
    show(Math.ceil(BAR_SECONDS - ((now / SECOND) % BAR_SECONDS)));
    timer = setTimeout(count, SECOND - (now % SECOND));
  };
  const restart = (): void => {
    clearTimeout(timer);
    if (document.hidden) return;
    if (isOpen.peek()) count();
    else show(null);
  };
  const stopWatching = effect(() => {
    void isOpen.value;
    untracked(restart);
  });
  document.addEventListener("visibilitychange", restart);
  return () => {
    stopWatching();
    document.removeEventListener("visibilitychange", restart);
    clearTimeout(timer);
  };
}
