import { effect, type ReadonlySignal, signal } from "@preact/signals";

/** True once `isSo` has been true for `ms` without a break. The timer exists only while somebody reads the signal. */
export function lasting(isSo: () => boolean, ms: number): ReadonlySignal<boolean> {
  let stop = (): void => {};
  const result = signal(false, {
    watched() {
      result.value = false; // whether it broke off while nobody looked is not known
      stop = effect(() => {
        if (!isSo()) {
          result.value = false;
          return;
        }
        const timer = setTimeout(() => (result.value = true), ms);
        return () => clearTimeout(timer);
      });
    },
    unwatched: () => stop(),
  });
  return result;
}
