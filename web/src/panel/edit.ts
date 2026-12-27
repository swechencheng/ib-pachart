/** What is being typed into a field, and when it counts. */

import { computed, effect, type ReadonlySignal, signal, untracked } from "@preact/signals";

export interface EditOptions {
  /** What the field stands for; null leaves it empty. */
  readonly value: ReadonlySignal<number | null>;
  /**
   * `at once`: every valid text, so that a key pressed next to the field already uses it.
   * `at the end`: only with Enter or when the field is left.
   */
  readonly counts: "at once" | "at the end";
  readonly write: (value: number) => string;
  /** Null when the text means nothing here. */
  readonly read: (text: string) => number | null;
  /** Where the arrow keys lead to, null when it goes no further. */
  readonly step: (from: number, by: number) => number | null;
  readonly apply: (value: number) => void;
  /** The typing has ended with a text that means nothing here. */
  readonly refuse?: () => void;
}

export interface Edit {
  readonly text: ReadonlySignal<string>;
  readonly isWrong: ReadonlySignal<boolean>;
  /** Something has been typed, and it is not finished yet. */
  readonly isTyping: ReadonlySignal<boolean>;
  /** The field has got the focus, perhaps in the middle of the typing, when the trader comes back from another window. */
  begin(): void;
  type(text: string): void;
  step(by: number): void;
  /** Enter, or the field is left. Nonsense turns back to what was there. */
  finish(): void;
  /** Escape: back to what was there at the beginning. */
  giveUp(): void;
  /** The field goes off: nobody has said that the text is complete. */
  forget(): void;
  /** The field goes away, and what is typed with it. */
  stop(): void;
}

export function createEdit(options: EditOptions): Edit {
  const { value, read, write, apply } = options;
  const isLive = options.counts === "at once";
  /** Null as long as the field shows its value. */
  const typed = signal<string | null>(null);
  let before = value.peek();

  const meant = (): number | null => (typed.peek() === null ? value.peek() : read(typed.peek() ?? ""));
  const applyNew = (number: number | null): void => {
    if (number !== null && number !== value.peek()) apply(number);
  };
  const forget = (): void => void (typed.value = null);
  const giveUp = (): void => {
    forget();
    if (isLive) applyNew(before);
  };
  // Somebody else has changed the value: a drag on the chart, a key beside the field.
  const stopListening = effect(() => {
    const now = value.value;
    untracked(() => {
      if (isLive && typed.peek() !== null && meant() !== now) typed.value = null;
    });
  });

  return {
    text: computed(() => typed.value ?? (value.value === null ? "" : write(value.value))),
    isWrong: computed(() => typed.value !== null && read(typed.value) === null),
    isTyping: computed(() => typed.value !== null),
    begin() {
      if (typed.peek() === null) before = value.peek();
    },
    type(text) {
      typed.value = text;
      if (isLive) applyNew(meant());
    },
    step(by) {
      const from = meant() ?? value.peek();
      const next = from === null ? null : options.step(from, by);
      if (next === null) return;
      typed.value = isLive ? null : write(next);
      if (isLive) applyNew(next);
    },
    finish() {
      if (typed.peek() === null) return;
      const number = meant();
      if (number === null) {
        giveUp();
        options.refuse?.();
        return;
      }
      typed.value = null;
      applyNew(number);
      before = value.peek();
    },
    giveUp,
    forget,
    stop() {
      stopListening();
      forget();
    },
  };
}
