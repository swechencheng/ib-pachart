import { type ReadonlySignal, useSignal } from "@preact/signals";
import { useLayoutEffect } from "preact/hooks";

/** A signal that always holds the newest `value`, for what is handed down as a property. */
export function useAsSignal<T>(value: T): ReadonlySignal<T> {
  const held = useSignal(value);
  useLayoutEffect(() => {
    held.value = value;
  });
  return held;
}
