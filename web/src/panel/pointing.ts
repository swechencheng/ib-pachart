/** Which key the trader points at, with the pointer or with the focus of the keyboard: the chart shows its lines. */

import { effect, type ReadonlySignal, type Signal, signal } from "@preact/signals";
import { useLayoutEffect } from "preact/hooks";
import { type Preview, preview } from "../state.ts";

/** What a key would do as lines on the chart, null while it is off. */
type Lines = ReadonlySignal<Preview | null>;

const pointed = signal<Lines | null>(null);
const focused = signal<Lines | null>(null);

export interface Pointing {
  /** The key has done its work: nothing is shown until the trader points at it again. */
  readonly forget: () => void;
  readonly handlers: {
    readonly onPointerEnter: (event: PointerEvent) => void;
    readonly onPointerLeave: () => void;
    readonly onFocus: (event: FocusEvent) => void;
    readonly onBlur: () => void;
  };
}

export function usePointing(lines: Lines): Pointing {
  const leave = (from: Signal<Lines | null>): void => {
    if (from.peek() === lines) from.value = null;
  };
  const forget = (): void => {
    leave(pointed);
    leave(focused);
  };
  // A key that is removed gets no event any more. A layout effect ends before the key is gone.
  useLayoutEffect(() => forget, [lines]);
  return {
    forget,
    handlers: {
      onPointerEnter(event) {
        if (event.pointerType !== "touch") pointed.value = lines;
      },
      onPointerLeave: () => leave(pointed),
      onFocus({ currentTarget }) {
        if (currentTarget instanceof Element && currentTarget.matches(":focus-visible")) focused.value = lines;
      },
      onBlur: () => leave(focused),
    },
  };
}

/** Keeps the lines on the chart in step. Returns the function that ends it and takes them away. */
export function followPointer(): () => void {
  const stop = effect(() => {
    preview.value = (pointed.value ?? focused.value)?.value ?? null;
  });
  return () => {
    stop();
    pointed.value = null;
    focused.value = null;
    preview.value = null;
  };
}
